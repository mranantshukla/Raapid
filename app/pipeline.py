"""Query pipeline: retrieve -> sanitise -> tool-calling loop -> parse/validate (one repair) -> ground each claim -> respond.

Design rules enforced here (not left to the prompt):
  * No chunk above the relevance threshold means no LLM call and an explicit refusal.
  * The model returns claims with chunk IDs only. Citation objects and excerpts are built by code from stored chunks.
  * Every claim must pass the deterministic checks in guardrails.check_claim against a cited chunk, or it is dropped.
  * A required tool failure (timeout, invalid arguments) ends the query with a controlled error, never a partial answer.
  * One repair attempt on JSON or schema failure, then an explicit error.
"""

from __future__ import annotations

import json
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from typing import Any

from pydantic import ValidationError

from app.config import Settings
from app.guardrails import (
    INJECTION_PATTERNS,
    best_excerpt,
    check_claim,
    extract_identifiers,
    identifier_missing,
    redact_phi,
    sanitize_for_model,
)
from app.llm import LLMError, build_llm
from app.models import (
    Citation,
    Claim,
    LLMAnswer,
    QueryResponse,
    RetrievedChunk,
    TraceEvent,
    ToolCall,
    ValidationReport,
)
from app.prompts import build_system_prompt, build_user_message
from app.retrieval import SearchOutcome, VectorIndex
from app.text_utils import content_tokens, icd_codes_in
from app.tools import TOOL_SCHEMAS, ToolRunner


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


@dataclass
class _Trace:
    events: list[TraceEvent] = field(default_factory=list)

    def add(self, stage: str, **detail: Any) -> None:
        self.events.append(TraceEvent(ts=_now(), stage=stage, detail=detail))


def parse_llm_answer(raw: str | None) -> LLMAnswer:
    """JSON parsing plus schema validation. Raises ValueError (includes json errors and pydantic ValidationError)."""
    if raw is None or not raw.strip():
        raise ValueError("Empty model response")
    text = raw.strip()
    if text.startswith("```"):
        text = text.strip("`").strip()
        if text.lower().startswith("json"):
            text = text[4:].strip()
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Malformed JSON at position {exc.pos}: {exc.msg}") from exc
    return LLMAnswer.model_validate(payload)


def _summarise_validation_error(exc: Exception) -> str:
    if isinstance(exc, ValidationError):
        parts = []
        for err in exc.errors()[:5]:
            loc = ".".join(str(p) for p in err.get("loc", ())) or "(root)"
            parts.append(f"{loc}: {err.get('msg', 'invalid')}")
        return "; ".join(parts)
    return str(exc)


class QueryPipeline:
    def __init__(
        self,
        settings: Settings,
        index: VectorIndex,
        tools: ToolRunner,
        corpus_texts: Callable[[], list[str]],
    ):
        self.settings = settings
        self.index = index
        self.tools = tools
        self._corpus_texts = corpus_texts

    # ------------------------------------------------------------------ public
    def inspect(self, query: str) -> dict[str, Any]:
        """Show exactly what the model would receive for this query. Never calls the model and is not stored."""
        raw = query.strip()
        identifiers = extract_identifiers(raw)
        missing_ids = identifier_missing(identifiers, self._corpus_texts())
        outcome = self.index.search(raw, k=self.settings.top_k, threshold=self.settings.retrieval_threshold,
                                    ambiguity_margin=self.settings.ambiguity_margin)
        context: list[dict[str, Any]] = []
        evidence: list[tuple[str, str, int | None, str]] = []
        for result in outcome.results:
            clean, removed = sanitize_for_model(result.text)
            context.append({"chunk_id": result.chunk_id, "doc_name": result.doc_name, "page": result.page,
                            "text_sent_to_model": clean, "removed_sentences": removed})
            evidence.append((result.chunk_id, result.doc_name, result.page, clean))
        query_for_model = redact_phi(raw)[0] if self.settings.redact_logs else raw
        return {
            "query": raw,
            "prompt_version": self.settings.prompt_version,
            "top_k": self.settings.top_k,
            "retrieval_threshold": self.settings.retrieval_threshold,
            "top_score": round(outcome.top_score, 4),
            "candidates_below_threshold": outcome.candidates_below_threshold,
            "retrieved": [{"chunk_id": r.chunk_id, "doc_name": r.doc_name, "page": r.page, "score": r.score,
                           "text": r.text} for r in outcome.results],
            "ambiguous": outcome.ambiguous,
            "ambiguity_detail": outcome.ambiguity_detail,
            "identifiers": identifiers,
            "missing_identifiers": missing_ids,
            "context": context,
            "system_prompt": build_system_prompt(self.settings.prompt_version),
            "user_message": build_user_message(query_for_model, evidence),
            "would_call_model": bool(outcome.results) and not missing_ids,
        }

    def run(self, query: str, faults: dict[str, Any] | None = None,
            allow_faults: bool | None = None) -> QueryResponse:
        # allow_faults lets the trusted evaluation harness inject faults even when user-facing injection is off.
        if allow_faults is not None and allow_faults != self.settings.allow_fault_injection:
            clone = QueryPipeline(replace(self.settings, allow_fault_injection=allow_faults),
                                  self.index, self.tools, self._corpus_texts)
            return clone.run(query, faults)
        query = query.strip()
        started = time.perf_counter()
        timings: dict[str, float] = {"retrieval_ms": 0.0, "llm_ms": 0.0, "tool_ms": 0.0, "validation_ms": 0.0}
        trace = _Trace()
        review: list[str] = []
        faults = faults or {}
        if faults and not self.settings.allow_fault_injection:
            faults = {}

        raw_query = query
        query_for_logs, phi_counts = redact_phi(raw_query) if self.settings.redact_logs else (raw_query, {})
        query_for_model = query_for_logs
        if phi_counts:
            review.append("phi_in_query")
        trace.add("received", query=query_for_logs, phi_redacted=phi_counts, faults=sorted(faults))

        ctx = _Context(self.settings, query_for_logs, trace, timings, started, self.index)

        # 1. Identifiers named in the query must exist in the ingested corpus (prevents wrong-patient answers).
        t0 = time.perf_counter()
        identifiers = extract_identifiers(raw_query)
        missing_ids = identifier_missing(identifiers, self._corpus_texts())
        trace.add("identifier_check", identifiers=identifiers, missing=missing_ids)
        if missing_ids:
            review.append("identifier_not_found")
            timings["validation_ms"] += (time.perf_counter() - t0) * 1000
            return ctx.refusal(
                reason=f"The identifier(s) {', '.join(missing_ids)} do not appear in any ingested document.",
                missing=[f"No record found for identifier {m}" for m in missing_ids],
                review=review,
            )

        # 2. Retrieval with threshold.
        t0 = time.perf_counter()
        outcome: SearchOutcome = self.index.search(
            raw_query, k=self.settings.top_k,
            threshold=self.settings.retrieval_threshold,
            ambiguity_margin=self.settings.ambiguity_margin,
        )
        timings["retrieval_ms"] = round((time.perf_counter() - t0) * 1000, 2)
        trace.add(
            "retrieval",
            top_score=round(outcome.top_score, 4),
            threshold=self.settings.retrieval_threshold,
            returned=[{"chunk_id": r.chunk_id, "score": r.score, "doc": r.doc_name} for r in outcome.results],
            below_threshold=outcome.candidates_below_threshold,
        )
        if not outcome.results:
            return ctx.refusal(
                reason="No ingested passage met the relevance threshold for this question.",
                missing=["No retrieved passage addresses the question."],
                review=review + ["insufficient_evidence"],
                retrieval=[],
                top_score=outcome.top_score,
            )
        if outcome.ambiguous:
            review.append("retrieval_ambiguity")
            trace.add("ambiguity", detail=outcome.ambiguity_detail)

        # 3. Sanitise evidence (remove instruction-like sentences) and enforce the context budget.
        evidence: list[tuple[str, str, int | None, str]] = []
        cleaned_by_id: dict[str, str] = {}
        used_results: list[RetrievedChunk] = []
        budget = 0
        for result in outcome.results:
            clean, removed = sanitize_for_model(result.text)
            if removed:
                result.instructions_removed = len(removed)
                review.append("prompt_injection_removed")
                trace.add("injection_removed", chunk_id=result.chunk_id, sentences=removed)
            if budget + len(clean) > self.settings.max_context_chars and evidence:
                trace.add("context_budget_reached", dropped_chunk=result.chunk_id)
                break
            budget += len(clean)
            evidence.append((result.chunk_id, result.doc_name, result.page, clean))
            cleaned_by_id[result.chunk_id] = clean
            used_results.append(result)

        # 4. LLM call with a bounded tool loop.
        system_prompt = build_system_prompt(self.settings.prompt_version)
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": build_user_message(query_for_model, evidence)},
        ]
        try:
            llm = build_llm(self.settings, faults)
        except (LLMError, ValueError) as exc:
            return ctx.error("llm_error", str(exc), used_results, review)

        tool_calls: list[ToolCall] = []
        tokens = {"prompt": 0, "completion": 0}
        tool_rounds = 0
        allow_tools = True
        try:
            while True:
                response = llm.chat(messages, tools=TOOL_SCHEMAS if allow_tools else None, json_mode=not allow_tools)
                timings["llm_ms"] += response.latency_ms
                tokens["prompt"] += response.prompt_tokens
                tokens["completion"] += response.completion_tokens
                trace.add("llm_call", model=response.model, requested_tools=[t.name for t in response.tool_calls],
                          content_chars=len(response.content or ""))
                if response.tool_calls and tool_rounds < self.settings.max_tool_rounds and allow_tools:
                    tool_rounds += 1
                    messages.append(response.assistant_message())
                    t0 = time.perf_counter()
                    for request in response.tool_calls:
                        delay = float(faults.get("tool_delay_s", 0.0) or 0.0)
                        call = self.tools.execute(request.name, request.arguments, request.call_id,
                                                  simulated_delay_s=delay)
                        tool_calls.append(call)
                        trace.add("tool_call", **call.model_dump(mode="json"))
                        if call.status != "success":
                            timings["tool_ms"] += (time.perf_counter() - t0) * 1000
                            code = "tool_timeout" if call.status == "timeout" else "tool_error"
                            return ctx.error(code, f"{call.name} failed: {call.error}", used_results, review,
                                             tool_calls=tool_calls, tokens=tokens)
                        messages.append({"role": "tool", "tool_call_id": request.call_id,
                                         "content": json.dumps(call.result, sort_keys=True)})
                    timings["tool_ms"] += (time.perf_counter() - t0) * 1000
                    allow_tools = False  # after tool results, ask for the structured answer without tools
                    continue
                content = response.content
                break
        except LLMError as exc:
            return ctx.error(exc.code, str(exc), used_results, review, tool_calls=tool_calls, tokens=tokens)

        # 5. Parse and validate, with one repair attempt.
        repairs = 0
        parse_errors: list[str] = []
        parsed: LLMAnswer | None = None
        while parsed is None:
            try:
                parsed = parse_llm_answer(content)
            except (ValueError, ValidationError) as exc:
                message = _summarise_validation_error(exc)
                parse_errors.append(message)
                trace.add("validation_failed", attempt=repairs, error=message, raw_excerpt=(content or "")[:300])
                if repairs >= self.settings.max_repair_attempts:
                    review.append("schema_validation_failed")
                    return ctx.error(
                        "schema_validation_failed",
                        "Model output failed schema validation after the repair attempt.",
                        used_results, review, tool_calls=tool_calls, tokens=tokens,
                        parse_errors=parse_errors, repairs=repairs,
                    )
                repairs += 1
                review.append("repair_used")
                messages.append({"role": "assistant", "content": content or ""})
                messages.append({
                    "role": "user",
                    "content": "Your previous response failed validation:\n" + message
                    + "\nReturn only the corrected JSON object that matches the schema.",
                })
                try:
                    retry = llm.chat(messages, tools=None, json_mode=True)
                except LLMError as exc:
                    return ctx.error(exc.code, str(exc), used_results, review, tool_calls=tool_calls, tokens=tokens)
                timings["llm_ms"] += retry.latency_ms
                tokens["prompt"] += retry.prompt_tokens
                tokens["completion"] += retry.completion_tokens
                content = retry.content
        trace.add("schema_valid", repairs=repairs, status=parsed.status, claims=len(parsed.claims))

        if parsed.status == "insufficient_evidence":
            return ctx.refusal(
                reason="The model reported that the retrieved evidence does not answer the question.",
                missing=list(parsed.missing_information) or ["The retrieved evidence does not answer the question."],
                review=review + ["insufficient_evidence"],
                retrieval=used_results,
                top_score=outcome.top_score,
                tool_calls=tool_calls, tokens=tokens, repairs=repairs, parse_errors=parse_errors,
            )

        # 6. Grounding validation, claim by claim.
        t0 = time.perf_counter()
        cited_index = {r.chunk_id: r for r in used_results}
        final_claims: list[Claim] = []
        citations: list[Citation] = []
        marker_for_chunk: dict[str, str] = {}
        dropped = 0
        inference_count = 0
        for proposed in parsed.claims:
            unknown = [cid for cid in proposed.chunk_ids if cid not in cited_index]
            if unknown:
                dropped += 1
                final_claims.append(Claim(text=proposed.text, kind=proposed.kind, supported=False,
                                          notes=[f"unknown_chunk_id:{','.join(unknown)}"]))
                continue
            check = check_claim(
                proposed.text,
                [(cid, cleaned_by_id[cid]) for cid in proposed.chunk_ids],
                self.settings.claim_overlap_threshold,
            )
            if not check.supported or check.best_chunk_id is None:
                dropped += 1
                final_claims.append(Claim(text=proposed.text, kind=proposed.kind, supported=False,
                                          support_score=check.support_score, notes=check.notes))
                continue
            source = cited_index[check.best_chunk_id]
            if source.chunk_id not in marker_for_chunk:
                marker = f"S{len(citations) + 1}"
                marker_for_chunk[source.chunk_id] = marker
                citations.append(Citation(
                    marker=marker, chunk_id=source.chunk_id, doc_id=source.doc_id, doc_name=source.doc_name,
                    page=source.page, excerpt=best_excerpt(proposed.text, source.text), score=source.score,
                ))
            if proposed.kind == "inference":
                inference_count += 1
            final_claims.append(Claim(text=proposed.text, kind=proposed.kind,
                                      citation_markers=[marker_for_chunk[source.chunk_id]],
                                      supported=True, support_score=check.support_score))
        timings["validation_ms"] += (time.perf_counter() - t0) * 1000

        supported_claims = [c for c in final_claims if c.supported]
        if dropped:
            review.append("unsupported_claims_dropped")
        if inference_count:
            review.append("inference_claims")
        trace.add("grounding", proposed=len(parsed.claims), supported=len(supported_claims), dropped=dropped)
        if not supported_claims:
            review.append("all_claims_rejected")
            return ctx.refusal(
                reason="No claim proposed by the model survived grounding checks against its cited passages.",
                missing=["Model claims could not be verified against the retrieved passages."],
                review=review + ["insufficient_evidence"],
                retrieval=used_results, top_score=outcome.top_score,
                tool_calls=tool_calls, tokens=tokens, repairs=repairs, parse_errors=parse_errors,
                claims=final_claims, proposed=len(parsed.claims),
            )

        # 7. Coverage of query terms and missing information.
        evidence_tokens = set()
        for _, _, _, text in evidence:
            evidence_tokens |= set(content_tokens(text))
        query_terms = list(dict.fromkeys(content_tokens(raw_query)))
        uncovered = [t for t in query_terms if t not in evidence_tokens]
        coverage = round(1 - len(uncovered) / len(query_terms), 3) if query_terms else 1.0
        missing = list(parsed.missing_information)
        if coverage < 0.6 and uncovered:
            review.append("low_query_coverage")
            missing.append(f"Query terms not found in retrieved evidence: {', '.join(uncovered)}")
        missing = list(dict.fromkeys(missing))

        # 8. Answer text: supported claims only, each followed by its citation marker.
        answer = " ".join(
            f"{c.text} " + "".join(f"[{m}]" for m in c.citation_markers) for c in supported_claims
        ).strip()
        answer_codes = icd_codes_in(answer)
        evidence_codes_ok = all(
            any(code in cleaned_by_id[cid] for cid in cleaned_by_id) for code in answer_codes
        )
        checks = {
            "schema_valid": True,
            "citations_resolve": all(cid in cited_index for cid in marker_for_chunk),
            "claims_grounded": dropped == 0,
            "codes_in_evidence": evidence_codes_ok,
            "no_instruction_text_in_answer": not any(p.search(answer) for p in INJECTION_PATTERNS),
            "retrieval_threshold_met": True,
        }
        # Confidence: heuristic, documented in confidence_basis. It is not a calibrated probability.
        mean_support = sum(c.support_score for c in supported_claims) / len(supported_claims)
        base = 0.5 * min(1.0, mean_support) + 0.3 * coverage + 0.2 * (1.0 if dropped == 0 else 0.0)
        penalties = 1.0
        if "retrieval_ambiguity" in review:
            penalties *= 0.7
        if "prompt_injection_removed" in review:
            penalties *= 0.9
        if repairs:
            penalties *= 0.85
        if inference_count:
            penalties *= 0.85
        confidence = round(min(0.95, max(0.0, base * penalties)), 2)  # capped: never presented as certainty

        validation = ValidationReport(
            schema_valid=True,
            grounding_valid=dropped == 0,
            repair_attempts=repairs,
            parse_errors=parse_errors,
            claims_proposed=len(parsed.claims),
            claims_dropped=dropped,
            checks=checks,
        )
        status = "answered"
        validation_status = "passed" if dropped == 0 and all(checks.values()) else "failed"
        review_reasons = list(dict.fromkeys(review)) or ["routine_demo_review"]
        trace.add("response", status=status, validation_status=validation_status, confidence=confidence)
        return ctx.build(
            status=status,
            answer=answer,
            claims=final_claims,
            citations=citations,
            tool_calls=tool_calls,
            retrieval=used_results,
            confidence=confidence,
            confidence_basis=_CONFIDENCE_BASIS,
            missing_information=missing,
            review_reasons=review_reasons,
            validation=validation,
            validation_status=validation_status,
            tokens=tokens,
        )


_CONFIDENCE_BASIS = (
    "Heuristic grounding score: 0.5 x mean claim-overlap score + 0.3 x query-term coverage + 0.2 x (no claims dropped), "
    "reduced by review triggers (ambiguity, removed injected text, repair, inference claims) and capped at 0.95. "
    "This is not a clinically calibrated probability of correctness."
)


class _Context:
    """Per-query helper that assembles QueryResponse objects consistently."""

    def __init__(self, settings: Settings, query: str, trace: _Trace, timings: dict[str, float],
                 started: float, index: VectorIndex):
        self.settings = settings
        self.query = query
        self.trace = trace
        self.timings = timings
        self.started = started
        self.query_id = f"qry_{uuid.uuid4().hex[:12]}"
        self.provider = settings.llm_provider
        self.model = settings.llm_model if settings.llm_provider != "mock" else "mock-extractive-v1"

    def _finish(self, **fields: Any) -> QueryResponse:
        total = round((time.perf_counter() - self.started) * 1000, 2)
        timings = {k: round(v, 2) for k, v in self.timings.items()}
        timings["total_ms"] = total
        base: dict[str, Any] = dict(
            query_id=self.query_id,
            query=self.query,
            provider=self.provider,
            model=self.model,
            is_mock=self.settings.is_mock,
            prompt_version=self.settings.prompt_version,
            latency_ms=timings,
            total_latency_ms=total,
            trace=list(self.trace.events),
        )
        base.update(fields)
        return QueryResponse(**base)

    def refusal(
        self,
        reason: str,
        missing: list[str],
        review: list[str],
        retrieval: list[RetrievedChunk] | None = None,
        top_score: float = 0.0,
        tool_calls: list[ToolCall] | None = None,
        tokens: dict[str, int] | None = None,
        repairs: int = 0,
        parse_errors: list[str] | None = None,
        claims: list[Claim] | None = None,
        proposed: int = 0,
    ) -> QueryResponse:
        self.trace.add("refusal", reason=reason)
        validation = ValidationReport(
            schema_valid=True, grounding_valid=True, repair_attempts=repairs,
            parse_errors=parse_errors or [], claims_proposed=proposed,
            claims_dropped=len([c for c in (claims or []) if not c.supported]),
            checks={"retrieval_threshold_met": bool(retrieval)},
        )
        return self._finish(
            status="insufficient_evidence",
            answer=f"Insufficient evidence. {reason} No answer was generated.",
            claims=claims or [],
            tool_calls=tool_calls or [],
            retrieval=retrieval or [],
            confidence=0.0,
            confidence_basis="Refused: no supported evidence, so no answer confidence is reported.",
            missing_information=missing,
            review_reasons=list(dict.fromkeys(review)),
            validation_status="passed",
            validation=validation,
            tokens=tokens or {"prompt": 0, "completion": 0},
        )

    def error(
        self,
        code: str,
        message: str,
        retrieval: list[RetrievedChunk],
        review: list[str],
        tool_calls: list[ToolCall] | None = None,
        tokens: dict[str, int] | None = None,
        parse_errors: list[str] | None = None,
        repairs: int = 0,
    ) -> QueryResponse:
        self.trace.add("error", code=code, message=message)
        validation = ValidationReport(
            schema_valid=code != "schema_validation_failed",
            grounding_valid=False,
            repair_attempts=repairs,
            parse_errors=parse_errors or [],
        )
        return self._finish(
            status="error",
            answer="",
            retrieval=retrieval,
            tool_calls=tool_calls or [],
            confidence=0.0,
            confidence_basis="Error: no answer produced, so no confidence is reported.",
            missing_information=[],
            review_reasons=list(dict.fromkeys(review + ["controlled_error"])),
            validation_status="failed",
            validation=validation,
            error=message,
            error_code=code,
            tokens=tokens or {"prompt": 0, "completion": 0},
        )

    def build(self, **fields: Any) -> QueryResponse:
        return self._finish(**fields)

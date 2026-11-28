"""Deterministic offline stand-in for an LLM. It is NOT a language model and its outputs are NOT model performance.

It reads the same prompt format the real pipeline sends (question + <chunk> blocks + tool messages) and performs:
  * an extractive answer: the best-matching sentences from the retrieved chunks, cited to their chunk IDs;
  * a tool call to lookup_icd10 when the question asks for a code and the evidence contains one;
  * a refusal when no sentence matches the question well enough.

Use it for offline demos, tests and reproducible evaluation runs. Every response it produces is labelled is_mock=true.
"""

from __future__ import annotations

import json
import math
import re
import time
import uuid
from typing import Any

from app.llm.base import LLMResponse, ToolCallRequest
from app.text_utils import content_tokens, icd_codes_in, split_sentences
from app.tools import ICD10_MOCK_TABLE

_CHUNK = re.compile(r'<chunk id="([^"]+)" doc="([^"]*)" page="([^"]*)">\n(.*?)\n</chunk>', re.S)
_QUESTION = re.compile(r"<question>(.*?)</question>", re.S)
_NEGATED_GAP = re.compile(r"\b(not|no)\b.*\b(documented|recorded|scanned|available)\b", re.I)
_ICD_INTENT = re.compile(r"\b(icd|icd-10|code|codes)\b", re.I)


class MockLLM:
    name = "mock"

    def __init__(self, model: str = "mock-extractive-v1"):
        self.model = model

    def chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        json_mode: bool = False,
    ) -> LLMResponse:
        started = time.perf_counter()
        user_text = next(m["content"] for m in messages if m["role"] == "user")
        query, chunks = _parse_context(user_text)
        tool_results = [json.loads(m["content"]) for m in messages if m["role"] == "tool"]

        if not tool_results and tools and _ICD_INTENT.search(query):
            requests = _icd_tool_requests(query, chunks)
            if requests:
                return self._respond(None, requests, started)

        content = _extractive_answer(query, chunks, tool_results)
        return self._respond(content, [], started)

    def _respond(self, content: str | None, requests: list[ToolCallRequest], started: float) -> LLMResponse:
        return LLMResponse(
            content=content,
            tool_calls=requests,
            latency_ms=round((time.perf_counter() - started) * 1000, 2),
            prompt_tokens=0,
            completion_tokens=0,
            model=self.model,
        )


def _parse_context(user_text: str) -> tuple[str, list[dict[str, Any]]]:
    question = _QUESTION.search(user_text)
    query = question.group(1).strip() if question else ""
    chunks = [
        {"chunk_id": cid, "doc": doc, "page": page, "text": text}
        for cid, doc, page, text in _CHUNK.findall(user_text)
    ]
    return query, chunks


def _icd_tool_requests(query: str, chunks: list[dict[str, Any]]) -> list[ToolCallRequest]:
    """Ask the tool about codes that appear in the evidence (at most two, from the highest-ranked chunk that has one)."""
    for chunk in chunks:
        codes = [c for c in dict.fromkeys(icd_codes_in(chunk["text"])) if c in ICD10_MOCK_TABLE]
        if codes:
            return [
                ToolCallRequest(call_id=f"call_{uuid.uuid4().hex[:8]}", name="lookup_icd10", arguments={"code": c})
                for c in codes[:2]
            ]
    return []


def _extractive_answer(query: str, chunks: list[dict[str, Any]], tool_results: list[dict[str, Any]]) -> str:
    q_terms = set(content_tokens(query))
    # Candidate sentences: (raw hits, order, sentence, chunk_id, matched terms).
    candidates: list[tuple[int, int, str, str, set[str]]] = []
    order = 0
    for chunk in chunks:
        for sent in split_sentences(chunk["text"]):
            order += 1
            if len(sent.split()) < 5:  # skip headings such as "Positive depression screening follow-up."
                continue
            matched = q_terms & set(content_tokens(sent))
            if matched:
                candidates.append((len(matched), order, sent, chunk["chunk_id"], matched))

    # Rank by IDF-weighted term matches over the retrieved sentences (BM25-style): a rare query term such as a drug
    # name outweighs a generic word such as "visit".
    n = max(1, len(candidates))
    df = {t: sum(t in c[4] for c in candidates) for t in q_terms}
    def weight(c: tuple[int, int, str, str, set[str]]) -> float:
        return sum(math.log((1 + n) / (1 + df[t])) + 1.0 for t in c[4])

    # Answer only when the best sentence matches at least two query terms (or every term, for short queries).
    best_required = min(2, len(q_terms))
    best_hits = max((c[0] for c in candidates), default=0)
    ranked = sorted(candidates, key=lambda c: (-weight(c), c[1]))
    selected = [(c[0], c[1], c[2], c[3]) for c in ranked[:3]] if best_hits >= best_required else []

    if not selected:
        return json.dumps(
            {
                "status": "insufficient_evidence",
                "claims": [],
                "missing_information": ["No retrieved passage addresses the question."],
            }
        )

    claims: list[dict[str, Any]] = []
    missing: list[str] = []
    for _, _, sent, cid in selected:
        claims.append({"text": sent, "kind": "fact", "chunk_ids": [cid]})
        if _NEGATED_GAP.search(sent):
            missing.append(f"Source states the item is absent: {sent}")

    for result in tool_results:
        if result.get("found") and result.get("code"):
            code = result["code"]
            holder = next((c for c in chunks if code in icd_codes_in(c["text"])), None)
            if holder is not None:
                claims.append(
                    {"text": f"{code}: {result['description']}.", "kind": "fact", "chunk_ids": [holder["chunk_id"]]}
                )

    return json.dumps({"status": "answered", "claims": claims, "missing_information": missing})

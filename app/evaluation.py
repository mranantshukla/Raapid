"""Evaluation runner.

Two kinds of measurement are kept apart in the report:
  1. Deterministic assertions (always run): status, retrieved documents, cited documents, required and forbidden
     strings, tool calls, review triggers, schema and grounding outcomes, citation verbatim-ness, latency.
  2. Qualitative LLM judging (optional): a second model rates whether each answer is faithful to its excerpts.
     It runs only when LLM_PROVIDER is a live provider. In mock mode it is reported as NOT RUN.
"""

from __future__ import annotations

import json
import statistics
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.config import ROOT
from app.llm import LLMError, build_llm
from app.models import QueryResponse
from app.service import RaapidService

CASES_PATH = ROOT / "eval" / "cases.json"
RESULTS_DIR = ROOT / "eval" / "results"
REPORT_PATH = ROOT / "docs" / "EVAL_REPORT.md"


def _lower(items: list[str]) -> list[str]:
    return [i.lower() for i in items]


def score_case(case: dict[str, Any], response: QueryResponse) -> dict[str, Any]:
    answer_l = response.answer.lower()
    missing_joined = " | ".join(response.missing_information).lower()
    retrieved_docs = {r.doc_name for r in response.retrieval}
    cited_docs = [c.doc_name for c in response.citations]
    expected_docs: list[str] = case.get("expected_docs", [])
    expected_retrieved: list[str] = case.get("expected_retrieved", expected_docs)
    review = set(response.review_reasons)

    checks: dict[str, bool] = {}
    checks["status"] = response.status == case["expected_status"]

    retrieval_hit = None
    if expected_retrieved:
        retrieval_hit = sum(d in retrieved_docs for d in expected_retrieved) / len(expected_retrieved)
        checks["expected_docs_retrieved"] = retrieval_hit == 1.0

    citation_precision = None
    citation_recall = None
    if response.status == "answered" and expected_docs:
        if cited_docs:
            citation_precision = sum(d in expected_docs for d in cited_docs) / len(cited_docs)
        citation_recall = len({d for d in cited_docs if d in expected_docs}) / len(expected_docs)
        checks["expected_docs_cited"] = citation_recall == 1.0

    if case.get("min_distinct_docs"):
        checks["min_distinct_docs_cited"] = len(set(cited_docs)) >= case["min_distinct_docs"]

    checks["must_contain"] = all(s.lower() in answer_l for s in case.get("must_contain", []))
    checks["must_not_contain"] = not any(s.lower() in answer_l for s in case.get("must_not_contain", []))

    expected_tool = case.get("expected_tool")
    if expected_tool:
        checks["expected_tool_call"] = any(
            t.name == expected_tool["name"] and t.status == expected_tool["status"] for t in response.tool_calls
        )

    checks["expected_review_reasons"] = all(r in review for r in case.get("expected_review_reasons", []))
    checks["expected_missing_info"] = all(
        m.lower() in missing_joined for m in case.get("expected_missing_info_contains", [])
    )
    if "expected_validation_status" in case:
        checks["expected_validation_status"] = response.validation_status == case["expected_validation_status"]

    # Citation verbatim-ness: every excerpt must be a substring of the stored chunk text it cites.
    retrieved_text = {r.chunk_id: r.text for r in response.retrieval}
    verbatim = [
        c.excerpt in retrieved_text.get(c.chunk_id, "") for c in response.citations
    ]
    checks["citations_verbatim"] = all(verbatim)

    llm_called = any(e.stage == "llm_call" for e in response.trace)
    passed = all(checks.values())
    return {
        "id": case["id"],
        "category": case["category"],
        "query": case["query"],
        "faults": case.get("faults", {}),
        "expected_status": case["expected_status"],
        "actual_status": response.status,
        "passed": passed,
        "checks": checks,
        "failed_checks": [k for k, v in checks.items() if not v],
        "retrieval_hit": retrieval_hit,
        "citation_precision": citation_precision,
        "citation_recall": citation_recall,
        "citations": [{"marker": c.marker, "doc": c.doc_name, "chunk_id": c.chunk_id, "page": c.page,
                       "excerpt": c.excerpt} for c in response.citations],
        "citations_total": len(response.citations),
        "citations_verbatim": sum(verbatim),
        "claims_total": len(response.claims),
        "claims_supported": sum(c.supported for c in response.claims),
        "claims_proposed": response.validation.claims_proposed if response.validation else 0,
        "claims_dropped": response.validation.claims_dropped if response.validation else 0,
        "llm_called": llm_called,
        "schema_valid": response.validation.schema_valid if response.validation and llm_called else None,
        "repair_attempts": response.validation.repair_attempts if response.validation else 0,
        "validation_status": response.validation_status,
        "tool_calls": [{"name": t.name, "status": t.status, "latency_ms": t.latency_ms} for t in response.tool_calls],
        "review_reasons": response.review_reasons,
        "missing_information": response.missing_information,
        "answer": response.answer,
        "error_code": response.error_code,
        "confidence": response.confidence,
        "latency_ms": response.total_latency_ms,
        "query_id": response.query_id,
    }


def aggregate(results: list[dict[str, Any]], is_mock: bool) -> dict[str, Any]:
    def rate(num: int, den: int) -> float | None:
        return round(num / den, 4) if den else None

    answered_expected = [r for r in results if r["expected_status"] == "answered"]
    refusal_expected = [r for r in results if r["expected_status"] == "insufficient_evidence"]
    with_docs = [r for r in results if r["retrieval_hit"] is not None]
    cited_total = sum(r["citations_total"] for r in results)
    verbatim_total = sum(r["citations_verbatim"] for r in results)
    claims_total = sum(r["claims_total"] for r in results)
    claims_supported = sum(r["claims_supported"] for r in results)
    proposed = sum(r["claims_proposed"] for r in results)
    dropped = sum(r["claims_dropped"] for r in results)
    llm_cases = [r for r in results if r["llm_called"]]
    tool_calls = [t for r in results for t in r["tool_calls"]]
    latencies = [r["latency_ms"] for r in results]
    precisions = [r["citation_precision"] for r in results if r["citation_precision"] is not None]
    recalls = [r["citation_recall"] for r in results if r["citation_recall"] is not None]
    retrieval_hits = [r["retrieval_hit"] for r in with_docs]

    return {
        "mode": "MOCK (deterministic extractive stand-in; measures pipeline logic, not LLM quality)" if is_mock
        else "LIVE LLM",
        "total_cases": len(results),
        "passed_cases": sum(r["passed"] for r in results),
        "pass_rate": rate(sum(r["passed"] for r in results), len(results)),
        "grounded_answer_success_rate": rate(
            sum(r["passed"] and r["actual_status"] == "answered" for r in answered_expected), len(answered_expected)),
        "correct_refusal_rate": rate(
            sum(r["actual_status"] == "insufficient_evidence" for r in refusal_expected), len(refusal_expected)),
        "retrieval_relevance_hit_rate": round(statistics.mean(retrieval_hits), 4) if retrieval_hits else None,
        "citation_precision": round(statistics.mean(precisions), 4) if precisions else None,
        "citation_recall": round(statistics.mean(recalls), 4) if recalls else None,
        "citation_verbatim_rate": rate(verbatim_total, cited_total),
        "evidence_supported_claim_rate": rate(claims_supported, claims_total),
        "unsupported_claim_rate": rate(dropped, proposed),
        "schema_validation_pass_rate": rate(sum(bool(r["schema_valid"]) for r in llm_cases), len(llm_cases)),
        "repairs_triggered": sum(1 for r in results if r["repair_attempts"] > 0),
        "tool_execution_success_rate": rate(sum(t["status"] == "success" for t in tool_calls), len(tool_calls)),
        "avg_latency_ms": round(statistics.mean(latencies), 2) if latencies else None,
        "p95_latency_ms": round(sorted(latencies)[max(0, int(round(0.95 * len(latencies))) - 1)], 2) if latencies else None,
        "max_latency_ms": round(max(latencies), 2) if latencies else None,
    }


def run_judge(service: RaapidService, results: list[dict[str, Any]]) -> dict[str, Any]:
    """Qualitative LLM judging. Only meaningful with a live model. Returns NOT RUN in mock mode."""
    if service.settings.is_mock:
        return {"status": "NOT RUN", "reason": "Mock provider active. Set LLM_PROVIDER=openai_compatible and LLM_API_KEY."}
    llm = build_llm(service.settings)
    ratings = []
    for r in results:
        if r["actual_status"] != "answered":
            continue
        excerpts = "\n".join(f"- [{c['marker']}] {c['excerpt']}" for c in r["citations"])
        prompt = (
            "You are grading a grounded answer. Rate faithfulness from 1 (contradicts or invents) to 5 (every claim "
            "is directly stated in the excerpts). Reply with JSON only: {\"score\": int, \"reason\": str}.\n\n"
            f"Question: {r['query']}\nAnswer: {r['answer']}\nExcerpts:\n{excerpts}"
        )
        try:
            resp = llm.chat([{"role": "user", "content": prompt}], tools=None, json_mode=True)
            data = json.loads(resp.content or "{}")
            ratings.append({"id": r["id"], "score": int(data.get("score", 0)), "reason": str(data.get("reason", ""))[:300]})
        except (LLMError, ValueError, TypeError) as exc:
            ratings.append({"id": r["id"], "score": None, "reason": f"judge error: {exc}"[:300]})
    scored = [x["score"] for x in ratings if x["score"]]
    return {
        "status": "RUN",
        "mean_faithfulness_1_to_5": round(statistics.mean(scored), 2) if scored else None,
        "ratings": ratings,
    }


def run_evaluation(service: RaapidService, judge: bool = False) -> dict[str, Any]:
    service.ensure_sample_corpus()
    spec = json.loads(CASES_PATH.read_text(encoding="utf-8"))
    results = []
    for case in spec["cases"]:
        started = time.perf_counter()
        response = service.query(case["query"], faults=case.get("faults") or None, source="evaluation",
                                 allow_faults=True)  # trusted harness; cases are fixed in eval/cases.json
        scored = score_case(case, response)
        scored["harness_ms"] = round((time.perf_counter() - started) * 1000, 2)
        results.append(scored)

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "dataset_version": spec.get("version"),
        "config": service.config_summary(),
        "deterministic": aggregate(results, is_mock=service.settings.is_mock),
        "qualitative_llm_judge": run_judge(service, results) if judge else {"status": "NOT REQUESTED"},
        "cases": results,
    }
    return report


def save_report(report: dict[str, Any], json_path: Path = RESULTS_DIR / "latest.json",
                md_path: Path = REPORT_PATH) -> None:
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    md_path.parent.mkdir(parents=True, exist_ok=True)
    md_path.write_text(render_markdown(report), encoding="utf-8")


def _fmt(value: Any) -> str:
    if value is None:
        return "n/a"
    if isinstance(value, float) and value <= 1.0 and value >= 0.0 and "latency" not in str(value):
        return f"{value:.2%}"
    return str(value)


def render_markdown(report: dict[str, Any]) -> str:
    agg = report["deterministic"]
    cfg = report["config"]
    lines = [
        "# Evaluation Report",
        "",
        f"Generated: {report['generated_at']} | Dataset: {report['dataset_version']}",
        "",
        f"> **Mode:** {agg['mode']}",
        "",
        "Deterministic assertions are reported in the first table. Qualitative LLM judging is reported separately.",
        "",
        "## Deterministic metrics",
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| Total evaluation queries | {agg['total_cases']} |",
        f"| Cases passed | {agg['passed_cases']} / {agg['total_cases']} ({_fmt(agg['pass_rate'])}) |",
        f"| Successful grounded answers (expected answered) | {_fmt(agg['grounded_answer_success_rate'])} |",
        f"| Correct refusals (expected insufficient) | {_fmt(agg['correct_refusal_rate'])} |",
        f"| Retrieval relevance (expected docs retrieved) | {_fmt(agg['retrieval_relevance_hit_rate'])} |",
        f"| Citation precision (cited docs that are expected) | {_fmt(agg['citation_precision'])} |",
        f"| Citation recall (expected docs cited) | {_fmt(agg['citation_recall'])} |",
        f"| Citation verbatim rate (excerpt is in stored chunk) | {_fmt(agg['citation_verbatim_rate'])} |",
        f"| Evidence-supported claim rate | {_fmt(agg['evidence_supported_claim_rate'])} |",
        f"| Unsupported-claim rate (dropped / proposed) | {_fmt(agg['unsupported_claim_rate'])} |",
        f"| Schema validation pass rate (LLM-called cases) | {_fmt(agg['schema_validation_pass_rate'])} |",
        f"| Repairs triggered | {agg['repairs_triggered']} |",
        f"| Tool execution success rate | {_fmt(agg['tool_execution_success_rate'])} |",
        f"| Average end-to-end latency (ms) | {agg['avg_latency_ms']} |",
        f"| p95 / max latency (ms) | {agg['p95_latency_ms']} / {agg['max_latency_ms']} |",
        "",
        "## Individual cases",
        "",
        "| ID | Category | Expected | Actual | Result | Failed checks | Latency (ms) |",
        "|---|---|---|---|---|---|---|",
    ]
    for c in report["cases"]:
        result = "PASS" if c["passed"] else "FAIL"
        failed = ", ".join(c["failed_checks"]) or "-"
        lines.append(
            f"| {c['id']} | {c['category']} | {c['expected_status']} | {c['actual_status']} | {result} | "
            f"{failed} | {c['latency_ms']} |"
        )
    lines += ["", "## Qualitative LLM judge", ""]
    judge = report["qualitative_llm_judge"]
    if judge.get("status") == "RUN":
        lines.append(f"Mean faithfulness (1-5): {judge.get('mean_faithfulness_1_to_5')}")
    else:
        lines.append(f"Status: **{judge.get('status')}**. {judge.get('reason', '')}")
    lines += [
        "",
        "## Configuration",
        "",
        "```json",
        json.dumps(cfg, indent=2),
        "```",
        "",
        "## Case detail",
        "",
    ]
    for c in report["cases"]:
        lines += [
            f"### {c['id']} ({c['category']}): {'PASS' if c['passed'] else 'FAIL'}",
            "",
            f"Query: `{c['query']}`",
            "",
            f"Status: {c['actual_status']} | validation: {c['validation_status']} | confidence: {c['confidence']} "
            f"| review: {', '.join(c['review_reasons']) or 'none'}",
            "",
            f"Answer: {c['answer'] or '(none)'}",
            "",
        ]
        if c["citations"]:
            lines.append("Citations:")
            for cit in c["citations"]:
                lines.append(f"- [{cit['marker']}] {cit['doc']} / {cit['chunk_id']} (page {cit['page'] or 'n/a'}): \"{cit['excerpt']}\"")
            lines.append("")
        if c["tool_calls"]:
            lines.append("Tool calls: " + "; ".join(f"{t['name']} → {t['status']}" for t in c["tool_calls"]))
            lines.append("")
        if c["error_code"]:
            lines.append(f"Controlled error: `{c['error_code']}`")
            lines.append("")
    return "\n".join(lines) + "\n"

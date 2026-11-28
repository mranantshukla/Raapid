"""Streamlit frontend. Every action calls the FastAPI backend (API_URL, default http://127.0.0.1:8000).

Run:  streamlit run app/ui/streamlit_app.py
"""

from __future__ import annotations

import os
from typing import Any

import httpx
import pandas as pd
import plotly.express as px
import streamlit as st

API_URL = os.getenv("API_URL", "http://127.0.0.1:8000").rstrip("/")
DISCLAIMER = (
    "Demonstration system using synthetic data only. Not a clinical decision-making tool and not an autonomous "
    "coding tool. Every output requires review by a qualified human."
)
STATUS_STYLE = {
    "answered": ("Supported answer", "success"),
    "insufficient_evidence": ("Insufficient evidence: refused", "warning"),
    "error": ("Controlled error: no answer", "error"),
}
FAULT_OPTIONS = {
    "malformed_json": "Malformed JSON once (tests repair path)",
    "unexpected_field": "Schema-violating extra field once",
    "invalid_citation": "Claim cites a chunk that was never retrieved",
    "rate_limit": "Simulated provider rate limit",
    "llm_timeout": "Simulated provider timeout",
    "tool_delay_s": "Tool latency beyond timeout (simulated)",
}

st.set_page_config(page_title="RAAPID Document Intelligence (Demo)", layout="wide")

# Apple-inspired styling layer on top of .streamlit/config.toml: system type stack, tight large headings,
# pill buttons in Apple blue, grey metric surfaces, and a translucent header.
APPLE_CSS = """
<style>
html, body, [class*="css"], .stMarkdown, p, label, button, input, textarea, select {
  font-family: -apple-system, BlinkMacSystemFont, "SF Pro Text", "Helvetica Neue", Arial, sans-serif !important;
  letter-spacing: -0.011em;
}
h1 { font-size: 46px !important; font-weight: 600 !important; letter-spacing: -0.03em !important; line-height: 1.08 !important; }
h2 { font-size: 30px !important; font-weight: 600 !important; letter-spacing: -0.022em !important; }
h3 { font-size: 21px !important; font-weight: 600 !important; letter-spacing: -0.015em !important; }
[data-testid="stHeader"] { background: rgba(255,255,255,0.72); backdrop-filter: saturate(180%) blur(20px); }
[data-testid="stSidebar"] { background: #f5f5f7; }
[data-testid="stSidebar"] h1 { font-size: 24px !important; }
[data-testid="stMetric"] { background: #f5f5f7; border-radius: 18px; padding: 18px 20px; }
[data-testid="stMetricValue"] { font-weight: 600 !important; letter-spacing: -0.025em !important; }
[data-testid="stMetricLabel"] { color: #6e6e73 !important; }
.stButton > button, .stDownloadButton > button {
  border-radius: 980px !important; padding: 8px 22px !important; font-size: 17px !important;
  border: 1px solid #0071e3 !important; color: #0071e3 !important; background: transparent !important;
}
.stButton > button:hover { background: #0071e3 !important; color: #ffffff !important; }
.stButton > button[kind="primary"] { background: #0071e3 !important; color: #ffffff !important; border: 0 !important; }
.stButton > button[kind="primary"]:hover { background: #0077ed !important; }
[data-baseweb="input"], [data-baseweb="textarea"], [data-baseweb="select"] > div { border-radius: 12px !important; }
[data-testid="stExpander"] { border: 0 !important; background: #f5f5f7; border-radius: 16px; }
.stAlert { border-radius: 18px !important; border: 0 !important; }
</style>
"""
st.markdown(APPLE_CSS, unsafe_allow_html=True)


# ---------------------------------------------------------------------- API helpers
def api(method: str, path: str, **kwargs: Any) -> tuple[bool, Any]:
    try:
        with httpx.Client(base_url=API_URL, timeout=kwargs.pop("timeout", 60.0)) as client:
            response = client.request(method, path, **kwargs)
    except httpx.HTTPError as exc:
        return False, f"Cannot reach the backend at {API_URL}: {type(exc).__name__}"
    try:
        body = response.json()
    except ValueError:
        body = response.text
    if response.status_code >= 400:
        detail = body.get("detail", body) if isinstance(body, dict) else body
        return False, f"HTTP {response.status_code}: {detail}"
    return True, body


def health() -> dict[str, Any] | None:
    ok, body = api("GET", "/health", timeout=5.0)
    return body if ok else None


def status_badge(status: str) -> None:
    label, kind = STATUS_STYLE.get(status, (status, "info"))
    getattr(st, kind)(f"**{label}**")


# ---------------------------------------------------------------------- sidebar
def sidebar() -> str:
    st.sidebar.title("RAAPID")
    st.sidebar.caption("Grounded document intelligence · demo")
    pages = ["Home", "Query Workspace", "Document Library", "Evaluation", "Execution History", "Model Settings"]
    page = st.sidebar.radio("Navigate", pages, key="nav", label_visibility="collapsed")
    info = health()
    if info is None:
        st.sidebar.error("Backend unreachable")
    else:
        mode = "MOCK LLM (offline, deterministic)" if info["mode"] == "mock" else "LIVE LLM"
        st.sidebar.success(f"Backend OK · {info['documents']} docs · {info['indexed_chunks']} chunks")
        st.sidebar.caption(f"Model mode: **{mode}**")
    st.sidebar.divider()
    st.sidebar.caption(DISCLAIMER)
    return page


# ---------------------------------------------------------------------- pages
REQUIREMENTS = [
    ("Ingest 5–10 synthetic documents (PDF/TXT)", "8 documents, one PDF with page references", "Document Library · corpus/", "Met"),
    ("Retrieve only from the ingested corpus", "Top-k with relevance threshold; no LLM call when nothing qualifies", "app/retrieval.py · E08", "Met"),
    ("Answer strictly from context, with citations", "Claims cite chunk IDs; excerpts are verbatim stored sentences", "app/pipeline.py · E09", "Met"),
    ("Call an external tool in the reasoning loop", "lookup_icd10 with timeout, status and arguments recorded", "app/tools.py · E06", "Met"),
    ("Schema-enforced JSON output", "Strict Pydantic models (extra fields rejected)", "app/models.py", "Met"),
    ("Retry / repair on malformed output", "One repair call with the validation error; then a controlled error", "E07 · tests/test_pipeline.py", "Met"),
    ("Refuse when evidence is insufficient", "Refusal before generation; model may also report insufficiency", "E03 · E08", "Met"),
    ("Flag partial evidence", "Unanswered parts listed as missing information", "E05", "Met"),
    ("Flag conflicting evidence for review", "Conflicting values across documents trigger review", "E04", "Met"),
    ("Resist prompt injection inside documents", "Instruction-like sentences removed before the model sees them", "E10 · app/guardrails.py", "Met"),
    ("Guard against the wrong patient", "Identifiers in a query must exist in the corpus", "E03", "Met"),
    ("Controlled errors: tool timeout, rate limit", "Typed error codes, no partial answers", "tests/test_pipeline.py", "Met"),
    ("Confidence and human-review signal", "Heuristic score (not calibrated); review always required", "QueryResponse", "Met"),
    ("Execution history with trace", "Every query stored with retrieval, tools, validation, timings", "Execution History", "Met"),
    ("Reproducible evaluation suite", "10 cases, deterministic checks, JSON and Markdown reports", "eval/cases.json · docs/EVAL_REPORT.md", "Met"),
    ("Prompt versions V1 → V2 with reasoning", "Both kept; V2 schema generated from the code", "docs/PROMPTS.md", "Written; not live-measured"),
    ("Chunking strategy and PHI/PII notes", "Reasoned chunk size and overlap; redaction and human-oversight notes", "docs/ARCHITECTURE.md", "Met"),
    ("Task 2 written answers", "Debugging, RAG vs long context vs fine-tuning, cost, failure modes, evaluation, deployment", "docs/TASK2_RESPONSE.md", "Met"),
    ("Swappable LLM provider, no key in code", "Mock and OpenAI-compatible adapters; key entered in the UI, memory only", "app/llm/ · Model Settings", "Met"),
    ("Live demo and 5–10 minute video", "Scripted demo; recording still to do", "docs/DEMO_SCRIPT.md", "Script ready; video not recorded"),
]

SAMPLE_QUESTIONS = [
    ("Get a grounded answer", "What metformin dose was continued at the diabetes follow-up?"),
    ("See a tool call", "Which ICD-10 code is documented for type 2 diabetes with diabetic CKD?"),
    ("See a refusal", "What is the eGFR for MRN SYN-999999?"),
    ("See a conflict flagged", "Within how many days must follow-up occur after a positive depression screening?"),
]


def _ask(question: str) -> None:
    st.session_state["question"] = question
    st.session_state["nav"] = "Query Workspace"


def page_home() -> None:
    st.title("RAAPID")
    st.caption("Grounded clinical and policy document intelligence · Applied AI Engineer MVP")
    st.markdown(
        "A working MVP that answers questions about clinical and policy documents **only from retrieved evidence**. "
        "Every claim cites a source passage, and anything the evidence does not support is refused or flagged for a person."
    )
    st.warning(DISCLAIMER)

    info = health()
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Backend", "Online" if info else "Offline")
    c2.metric("Documents", info["documents"] if info else "–")
    c3.metric("Indexed chunks", info["indexed_chunks"] if info else "–")
    c4.metric("Model", "Mock" if (info or {}).get("mode") == "mock" else "Live")

    st.subheader("Try it in one click")
    cols = st.columns(len(SAMPLE_QUESTIONS))
    for col, (label, question) in zip(cols, SAMPLE_QUESTIONS):
        col.button(label, on_click=_ask, args=(question,), use_container_width=True, help=question)

    st.subheader("Performance (latest evaluation run)")
    ok, report = api("GET", "/evaluations/latest")
    if not ok:
        st.info("No evaluation has been run yet. Open **Evaluation** and click *Run evaluation suite*.")
    else:
        agg = report["deterministic"]
        p1, p2, p3, p4 = st.columns(4)
        p1.metric("Cases passed", f"{agg['passed_cases']} / {agg['total_cases']}")
        p2.metric("Correct refusals", f"{agg['correct_refusal_rate']:.0%}" if agg["correct_refusal_rate"] is not None else "n/a")
        p3.metric("Citations verbatim", f"{agg['citation_verbatim_rate']:.0%}" if agg["citation_verbatim_rate"] is not None else "n/a")
        p4.metric("Unsupported claims", f"{agg['unsupported_claim_rate']:.0%}" if agg["unsupported_claim_rate"] is not None else "n/a")
        q1, q2, q3, q4 = st.columns(4)
        q1.metric("Avg latency (ms)", agg["avg_latency_ms"])
        q2.metric("p95 latency (ms)", agg["p95_latency_ms"])
        q3.metric("Schema validation", f"{agg['schema_validation_pass_rate']:.0%}" if agg["schema_validation_pass_rate"] is not None else "n/a")
        q4.metric("Tool success", f"{agg['tool_execution_success_rate']:.0%}" if agg["tool_execution_success_rate"] is not None else "n/a")
        st.caption(
            f"{agg['mode']}. Latency excludes any live model call. Generated {report['generated_at']}. "
            "These figures come from the deterministic suite, not from an LLM benchmark."
        )

    st.subheader("Assignment requirements: what is built and where")
    st.dataframe(
        pd.DataFrame(REQUIREMENTS, columns=["Requirement", "How it is met", "Evidence", "Status"]),
        use_container_width=True, hide_index=True,
    )

    st.subheader("How to review this project")
    st.markdown(
        "1. **Try it:** click a sample question above, then open the inspector to see the tool call, validation and trace.\n"
        "2. **Check the reliability paths:** in Query Workspace, open *Demo fault injection* and choose a fault.\n"
        "3. **Re-run the evaluation:** open *Evaluation* and run the suite. Results are deterministic in mock mode.\n"
        "4. **Read the reasoning:** `docs/ARCHITECTURE.md`, `docs/TASK2_RESPONSE.md` and `docs/READINESS_REVIEW.md`, "
        "which lists known gaps."
    )


def page_documents() -> None:
    st.header("Document Library")
    st.caption("Upload synthetic PDF or TXT documents. Each document is extracted, chunked and indexed.")

    col_up, col_sample = st.columns([3, 1])
    with col_up:
        uploaded = st.file_uploader("Upload PDF or TXT (synthetic only)", type=["pdf", "txt"])
        if uploaded is not None and st.button("Ingest uploaded file", type="primary"):
            ok, body = api("POST", "/documents", files={"file": (uploaded.name, uploaded.getvalue())})
            if ok:
                st.success(f"Ingested {body['name']}: {body['chunk_count']} chunks.")
            else:
                st.error(f"Ingestion failed: {body}")
    with col_sample:
        st.write("")
        st.write("")
        if st.button("Load sample corpus"):
            ok, body = api("POST", "/corpus/sample")
            st.success(f"Loaded {body['count']} sample documents.") if ok else st.error(body)

    ok, docs = api("GET", "/documents")
    if not ok:
        st.error(docs)
        return
    if not docs:
        st.info("The library is empty. Upload a document or load the sample corpus to begin.")
        return

    table = pd.DataFrame([
        {
            "Document": d["name"],
            "Type": d["file_type"].upper(),
            "Status": d["status"],
            "Pages": d["pages"],
            "Chunks": d["chunk_count"],
            "Characters": d["char_count"],
            "Metadata": "; ".join(f"{k}: {v}" for k, v in d["metadata"].items())[:160],
            "Ingested": d["ingested_at"],
            "Error": d["error"] or "",
        }
        for d in docs
    ])
    st.dataframe(table, use_container_width=True, hide_index=True)

    names = {d["doc_id"]: d["name"] for d in docs}
    selected = st.selectbox("Inspect a document", list(names), format_func=lambda k: names[k])
    ok, detail = api("GET", f"/documents/{selected}")
    if not ok:
        st.error(detail)
        return
    doc, chunks = detail["document"], detail["chunks"]
    st.subheader(doc["name"])
    st.json(doc["metadata"] or {"metadata": "none found in header"}, expanded=False)
    if doc["status"] == "failed":
        st.error(doc["error"])
    for chunk in chunks:
        location = f"page {chunk['page']}" if chunk["page"] else "text file"
        with st.expander(f"{chunk['chunk_id']} · {location} · {len(chunk['text'])} chars"):
            st.write(chunk["text"])
    if st.button("Delete this document", type="secondary"):
        ok, body = api("DELETE", f"/documents/{selected}")
        st.success("Deleted.") if ok else st.error(body)
        st.rerun()


def render_response(resp: dict[str, Any], heading: str = "Result") -> None:
    st.subheader(heading)
    mode = "MOCK LLM (deterministic, not model performance)" if resp.get("is_mock") else f"LIVE: {resp.get('model')}"
    st.caption(f"Query ID {resp['query_id']} · {mode} · prompt {resp.get('prompt_version')} · {resp['created_at']}")
    status_badge(resp["status"])
    if resp.get("error"):
        st.error(f"{resp.get('error_code')}: {resp['error']}")

    # 1. Evidence first, before the answer.
    st.markdown("#### 1. Retrieved evidence")
    if not resp["retrieval"]:
        st.info("No passage met the relevance threshold, so no LLM call was made.")
    for r in resp["retrieval"]:
        location = f"page {r['page']}" if r["page"] else "text"
        cited = any(c["chunk_id"] == r["chunk_id"] for c in resp["citations"])
        flag = " · cited" if cited else ""
        removed = f" · {r['instructions_removed']} instruction-like sentence(s) removed" if r.get("instructions_removed") else ""
        with st.expander(f"{r['chunk_id']} · {r['doc_name']} · {location} · score {r['score']}{flag}{removed}"):
            st.write(r["text"])

    # 2. Structured answer.
    st.markdown("#### 2. Answer")
    if resp["status"] == "answered":
        st.write(resp["answer"])
        if resp["claims"]:
            st.dataframe(pd.DataFrame([{
                "Claim": c["text"], "Kind": c["kind"], "Citations": ", ".join(c["citation_markers"]) or "-",
                "Grounded": "yes" if c["supported"] else "dropped",
            } for c in resp["claims"]]), use_container_width=True, hide_index=True)
        st.markdown("**Citations**")
        for c in resp["citations"]:
            page = f", page {c['page']}" if c["page"] else ""
            st.markdown(f"- **[{c['marker']}]** {c['doc_name']} · `{c['chunk_id']}`{page}")
            st.markdown(f"  > {c['excerpt']}")
    else:
        st.write(resp["answer"])

    if resp["missing_information"]:
        st.markdown("**Missing information**")
        for item in resp["missing_information"]:
            st.markdown(f"- {item}")

    # 3. Answer inspector.
    st.markdown("#### 3. Answer inspector")
    tabs = st.tabs(["Tool calls", "Confidence & review", "Validation", "Latency", "Trace"])
    with tabs[0]:
        if not resp["tool_calls"]:
            st.info("No tool was called for this query.")
        for t in resp["tool_calls"]:
            st.markdown(f"**{t['name']}** · status `{t['status']}` · {t['latency_ms']} ms")
            st.json({"arguments": t["arguments"], "result": t["result"], "error": t["error"]}, expanded=False)
    with tabs[1]:
        st.metric("Confidence (heuristic, not calibrated)", f"{resp['confidence']:.2f}")
        st.caption(resp["confidence_basis"])
        st.write("**Human review required:** " + ("yes" if resp["human_review_required"] else "no"))
        st.write("**Review reasons:** " + (", ".join(resp["review_reasons"]) or "none"))
    with tabs[2]:
        st.write(f"**Validation status:** `{resp['validation_status']}`")
        v = resp.get("validation")
        if v:
            st.json(v, expanded=False)
    with tabs[3]:
        lat = resp["latency_ms"]
        st.dataframe(pd.DataFrame([{"Stage": k, "ms": v} for k, v in lat.items()]),
                     hide_index=True, use_container_width=True)
        st.caption(f"Tokens: {resp.get('tokens')} (mock provider reports 0)")
    with tabs[4]:
        st.json(resp["trace"], expanded=False)
    st.caption(resp["disclaimer"])


def _load_example() -> None:
    choice = st.session_state.get("example_choice", "")
    if choice:
        st.session_state["question"] = choice.split(": ", 1)[1]


def page_query() -> None:
    st.header("Query Workspace")
    st.caption("Ask a question. Answers come only from retrieved passages, and every claim must cite a chunk.")
    ok, examples = api("GET", "/examples")
    example_list = examples if ok else []
    st.session_state.setdefault("question", "")
    st.selectbox(
        "Start from an example (from the evaluation set)",
        [""] + [f"{e['id']} · {e['category'].replace('_', ' ')}: {e['query']}" for e in example_list],
        key="example_choice", on_change=_load_example, format_func=lambda v: v or "— choose an example or type below —",
    )
    chosen = st.session_state.get("example_choice", "")
    default_faults: list[str] = []
    if chosen:
        ex = next((e for e in example_list if chosen.startswith(e["id"] + " ")), None)
        if ex:
            default_faults = list((ex.get("faults") or {}).keys())

    query = st.text_area("Question", key="question", height=80,
                         placeholder="e.g. Which ICD-10 code is documented for type 2 diabetes with diabetic CKD?")
    faults_selected: list[str] = []
    with st.expander("Demo fault injection (for testing reliability paths only)"):
        faults_selected = st.multiselect(
            "Faults to inject into this query", list(FAULT_OPTIONS), default=default_faults,
            format_func=lambda k: FAULT_OPTIONS[k],
        )
    if st.button("Submit query", type="primary", disabled=not query.strip()):
        payload: dict[str, Any] = {"query": query.strip()}
        if faults_selected:
            payload["faults"] = {k: (3.0 if k == "tool_delay_s" else 1) for k in faults_selected}  # 3s exceeds the 2s tool timeout
        with st.spinner("Retrieving evidence and generating a grounded answer..."):
            ok, body = api("POST", "/query", json=payload)
        if ok:
            st.session_state["last_response"] = body
        else:
            st.error(body)
    if "last_response" in st.session_state:
        render_response(st.session_state["last_response"], heading="Latest query")


def page_evaluation() -> None:
    st.header("Evaluation Dashboard")
    st.caption("Deterministic assertions run on every query in the evaluation set. Qualitative LLM judging is separate.")
    col_run, col_judge = st.columns([1, 1])
    with col_run:
        run = st.button("Run evaluation suite", type="primary")
    with col_judge:
        judge = st.checkbox("Also run qualitative LLM judge (live provider only)")
    if run:
        with st.spinner("Running evaluation cases..."):
            ok, body = api("POST", f"/evaluations?judge={'true' if judge else 'false'}", timeout=300.0)
        if ok:
            st.session_state["evaluation"] = body
        else:
            st.error(body)
    if "evaluation" not in st.session_state:
        ok, body = api("GET", "/evaluations/latest")
        if ok:
            st.session_state["evaluation"] = body
        else:
            st.info("No evaluation has been run yet. Click **Run evaluation suite**.")
            return

    report = st.session_state["evaluation"]
    agg = report["deterministic"]
    st.warning(f"**Mode:** {agg['mode']}")
    st.caption(f"Generated {report['generated_at']} · dataset {report['dataset_version']}")

    def pct(v: float | None) -> str:
        return "n/a" if v is None else f"{v:.0%}"

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Evaluation queries", agg["total_cases"])
    c2.metric("Cases passed", f"{agg['passed_cases']} / {agg['total_cases']}")
    c3.metric("Grounded answers succeeded", pct(agg["grounded_answer_success_rate"]))
    c4.metric("Correct refusals", pct(agg["correct_refusal_rate"]))
    c5, c6, c7, c8 = st.columns(4)
    c5.metric("Citation precision", pct(agg["citation_precision"]))
    c6.metric("Citation verbatim rate", pct(agg["citation_verbatim_rate"]))
    c7.metric("Schema validation pass", pct(agg["schema_validation_pass_rate"]))
    c8.metric("Unsupported-claim rate", pct(agg["unsupported_claim_rate"]))
    c9, c10, c11 = st.columns(3)
    c9.metric("Tool execution success", pct(agg["tool_execution_success_rate"]))
    c10.metric("Average latency (ms)", agg["avg_latency_ms"])
    c11.metric("p95 latency (ms)", agg["p95_latency_ms"])

    cases = report["cases"]
    st.markdown("#### Individual test cases")
    frame = pd.DataFrame([{
        "ID": c["id"], "Category": c["category"], "Expected": c["expected_status"], "Actual": c["actual_status"],
        "Result": "PASS" if c["passed"] else "FAIL", "Failed checks": ", ".join(c["failed_checks"]) or "-",
        "Latency (ms)": c["latency_ms"],
    } for c in cases])
    st.dataframe(frame, use_container_width=True, hide_index=True)
    fig = px.bar(frame, x="ID", y="Latency (ms)", color="Result",
                 color_discrete_map={"PASS": "#4B6E8A", "FAIL": "#A63D40"}, title="End-to-end latency per case")
    fig.update_layout(height=300, margin=dict(l=10, r=10, t=40, b=10))
    st.plotly_chart(fig, use_container_width=True)
    for c in cases:
        with st.expander(f"{c['id']} · {c['category']} · {'PASS' if c['passed'] else 'FAIL'}"):
            st.write(f"**Query:** {c['query']}")
            st.write(f"**Answer:** {c['answer'] or '(none)'}")
            st.write("**Checks:** " + ", ".join(f"{k}={'ok' if v else 'FAIL'}" for k, v in c["checks"].items()))
            st.write("**Review reasons:** " + (", ".join(c["review_reasons"]) or "none"))
    st.markdown("#### Qualitative LLM judge")
    judge = report["qualitative_llm_judge"]
    if judge.get("status") == "RUN":
        st.write(f"Mean faithfulness (1-5): {judge.get('mean_faithfulness_1_to_5')}")
    else:
        st.info(f"{judge.get('status')}: {judge.get('reason', 'Requires a live LLM provider.')}")


def page_history() -> None:
    st.header("Execution History")
    st.caption("Every query processed by the backend, with its retrieval, tool calls, validation and timing.")
    ok, runs = api("GET", "/runs", params={"limit": 200})
    if not ok:
        st.error(runs)
        return
    if not runs:
        st.info("No queries have been run yet.")
        return
    st.dataframe(pd.DataFrame([{
        "Run ID": r["run_id"], "Time (UTC)": r["created_at"], "Source": r["source"], "Query": r["query"],
        "Status": r["status"], "Validation": r["validation_status"], "Latency (ms)": r["total_latency_ms"],
    } for r in runs]), use_container_width=True, hide_index=True)
    selected = st.selectbox("Open a run", [r["run_id"] for r in runs])
    ok, body = api("GET", f"/runs/{selected}")
    if ok:
        render_response(body, heading=f"Run {selected}")
    else:
        st.error(body)


PRESETS = {
    "Mock (offline, no key)": ("mock", "", ""),
    "Local open-source model via Ollama (no key)": ("openai_compatible", "http://localhost:11434/v1", ""),
    "Custom OpenAI-compatible endpoint": ("openai_compatible", "", ""),
}


def page_model_settings() -> None:
    st.header("Model Settings")
    st.caption(
        "Choose the model that answers questions. The key you enter is kept in this server's memory only. "
        "It is never written to disk and never shown again. Restarting the server clears it."
    )
    ok, current = api("GET", "/llm/config")
    if not ok:
        st.error(current)
        return
    st.subheader("Current")
    key_text = f"key {current['api_key_hint']}" if current["api_key_set"] else "no key"
    if current["is_mock"]:
        st.info("Using the **mock** model (deterministic, offline). Results are not model performance.")
    else:
        st.success(f"Using **{current['model']}** at `{current['base_url']}` ({key_text}, source: {current['source']}).")

    st.subheader("Change")
    preset = st.selectbox("Preset", list(PRESETS), key="preset")
    default_provider, default_url, _ = PRESETS[preset]
    provider = st.radio("Provider", ["mock", "openai_compatible"], index=0 if default_provider == "mock" else 1,
                        horizontal=True, key=f"provider_{preset}")
    base_url = st.text_input("Base URL (OpenAI-compatible)", value=default_url, key=f"url_{preset}",
                             placeholder="https://your-provider.example/v1",
                             help="The server calls this address. Local models only work when the server runs on the same machine.")
    model = st.text_input("Model name", value=current.get("model") or "", key=f"model_{preset}",
                          help="The exact model identifier the endpoint expects, for example one you pulled with Ollama.")
    api_key = st.text_input("API key (leave blank for local models)", type="password", key=f"key_{preset}",
                            help="Issued to your own account by the provider. Not stored on disk.")

    col_save, col_test, col_reset = st.columns(3)
    if col_save.button("Save", type="primary"):
        body: dict[str, Any] = {"provider": provider, "base_url": base_url or None, "model": model or None}
        if api_key:
            body["api_key"] = api_key
        elif provider == "mock" or not current["api_key_set"]:
            body["api_key"] = ""
        ok, res = api("PUT", "/llm/config", json=body)
        st.success("Saved.") if ok else st.error(res)
        st.rerun() if ok else None
    if col_test.button("Test connection"):
        with st.spinner("Sending a test request..."):
            ok, res = api("POST", "/llm/test", timeout=90.0)
        if ok and res.get("ok"):
            st.success(f"Connected: model {res['model']} replied in {res['latency_ms']} ms.")
        else:
            st.error(f"Connection failed ({res.get('error_code', 'error')}): {res.get('error', res)}")
    if col_reset.button("Reset to server default"):
        ok, res = api("DELETE", "/llm/config")
        st.success("Reset.") if ok else st.error(res)
        st.rerun() if ok else None


page = sidebar()
if page != "Home":
    st.title("Grounded Clinical & Policy Document Intelligence")
    st.caption("Synthetic-data MVP for the RAAPID Applied AI Engineer assignment.")
if page == "Home":
    page_home()
elif page == "Document Library":
    page_documents()
elif page == "Query Workspace":
    page_query()
elif page == "Evaluation":
    page_evaluation()
elif page == "Model Settings":
    page_model_settings()
else:
    page_history()

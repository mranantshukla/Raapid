# RAAPID Applied AI Engineer: Project Overview

**What this is.** A working grounded document-intelligence MVP. It answers questions about clinical notes and policy documents using only retrieved evidence, cites every claim to a source passage, calls an external tool in its reasoning loop, validates structured output against a schema, and refuses or flags anything the evidence does not support. It was built as the RAAPID take-home assignment (Task 1 build and Task 2 written answers).

**Synthetic data only.** Not a clinical or coding decision tool. Every output is marked for human review.

## Try it

- **Live web app:** https://raapid-api.vercel.app/app (protected by Vercel Authentication; API docs at `/docs`).
- **Live API:** https://raapid-api.vercel.app.
- **Full app locally:** `pip install -r requirements.txt -r requirements-ui.txt`, then `scripts/run_mvp.sh`. The UI opens at http://localhost:8501.
- **Five-minute review:** open the **Home** page and click *See a tool call*, *See a refusal* and *See a conflict flagged*.

## Screenshots

| | |
|---|---|
| ![Home: requirements matrix and performance](screenshots/01-home.png) | ![Grounded answer with citations](screenshots/02-query-answer.png) |
| ![Answer inspector: tool calls and validation](screenshots/03-inspector-tools.png) | ![Evaluation dashboard](screenshots/05-evaluation.png) |

## What it demonstrates

| Skill | Where to look |
|---|---|
| Grounded RAG: chunking with reasoning, threshold retrieval, citations built by code, verbatim excerpts | `app/ingestion.py`, `app/retrieval.py`, `app/pipeline.py`, `docs/ARCHITECTURE.md` §2 |
| Claim-level verification: numbers, codes and overlap checked against the cited passage | `app/guardrails.py`, `tests/test_guardrails_and_retrieval.py` |
| Tool calling inside the loop, with timeouts and auditable records | `app/tools.py`, eval case E06 |
| Structured output: strict schemas, one repair path, controlled errors | `app/models.py`, `tests/test_pipeline.py` |
| Safety: prompt-injection removal, wrong-patient guard, PHI redaction in history, human review on every answer | eval cases E03, E10; `docs/ARCHITECTURE.md` §4–6 |
| Evaluation engineering: deterministic suite, separate qualitative judge, reproducible reports | `eval/cases.json`, `app/evaluation.py`, `docs/EVAL_REPORT.md` |
| Deployment: FastAPI on Vercel with a write-locked public configuration, Streamlit UI, one-command launcher | `api/index.py`, `vercel.json`, `scripts/run_mvp.sh` |
| Honest engineering: failures found by evaluation were fixed and documented, and the gaps are listed | `docs/READINESS_REVIEW.md`, `docs/PLAN.md` |

## Measured results

Source: `eval/results/latest.json` (generated 2026-11-28). Mock LLM mode: these measure pipeline logic, not model quality.

| Metric | Value | Notes |
|---|---|---|
| Evaluation cases passed | 10 / 10 | Deterministic assertions. The first run passed 5 of 10. |
| Correct refusals | 100% | Including unknown patient identifier and unsupported clinical question |
| Citations verbatim in stored text | 100% | Excerpts are checked against the chunk they cite |
| Unsupported claims dropped | 0% | Of claims the model proposed, none needed dropping in the mock run |
| Schema validation pass (LLM-called cases) | 100% | One repair triggered in the malformed-JSON case |
| Tool execution success | 100% | `lookup_icd10` calls in the reasoning loop |
| Average end-to-end latency | 1.57 ms | Pipeline only, with the mock. Excludes any live model call. |
| p95 latency | 2.83 ms | Same caveat |
| Automated tests | 76 passing | Ingestion, guardrails, retrieval, tools, LLM adapters, pipeline failure paths, API, evaluation gate |

**Not measured yet:** live model quality, live latency and cost, and the comparison between prompt V1 and V2. Each needs a live provider run, which was not performed.

## Known limitations (stated up front)

- The default model is a deterministic mock. Live-model behaviour is implemented and tested against a mock HTTP transport only.
- Retrieval is lexical (hashed TF-IDF with a small clinical abbreviation list). Paraphrases without shared words are missed.
- The evaluation set is small and was written alongside the corpus, and some ranking fixes were tuned on those cases. The 10/10 result is optimistic.
- Confidence is a heuristic and is not calibrated.
- No authentication in the app itself. The public deployment is protected by Vercel Authentication.

## What I would build next

1. A live evaluation with prompts V1 and V2, recording the model ID and date.
2. Embedding-based retrieval, measured for recall on adjudicated queries.
3. Collapse the tool round-trip to a single model call (the highest-leverage cost change in `docs/TASK2_RESPONSE.md`).
4. Authentication, Postgres storage and a de-identification service before any real data.

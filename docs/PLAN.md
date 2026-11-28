# Implementation Plan and Acceptance Criteria

Status: working plan for the RAAPID Applied AI Engineer MVP. Demonstration system only. Synthetic data only.

## 1. Repository inspection (Phase 1)

- The take-home repository (branch `claude/focused-faraday-q8ih1h`) had **no commits and no files** at start. Nothing existing needed to be preserved, so there was nothing to reuse.
- Environment: Python 3.13, no `OPENAI_API_KEY` / `LLM_API_KEY` present, outbound package installs work through the proxy. The LLM path therefore runs in a **deterministic mock mode** here; the OpenAI-compatible adapter is implemented and tested against an `httpx.MockTransport`, but has **not** been exercised against a live provider.

## 2. Design decisions

| Concern | Decision | Reason |
|---|---|---|
| Embeddings | Default: deterministic hashed TF-IDF (word uni+bigrams, crc32 hashing, numpy cosine). Optional: Sentence Transformers behind `EMBEDDING_PROVIDER=sentence_transformers`. | Runs offline and reproducibly. Lexical retrieval is weaker on paraphrase; this is stated as a limitation. |
| Vector store | In-memory numpy matrix rebuilt from SQLite on ingestion. | Corpus is small; FAISS adds nothing at this size. |
| LLM | `LLMClient` protocol; `openai_compatible` adapter (httpx, any OpenAI-style base URL) and `mock` provider. | Provider switch without touching core code. |
| Output contract | The LLM emits only `LLMAnswer` (claims with chunk IDs). The system builds the answer string, citations and excerpts. | Citations cannot be fabricated by the model; excerpts are verbatim substrings of stored chunks. |
| Tool calling | OpenAI-style function calling, executed through a `ToolRunner` with a timeout; results are fed back into the loop. | Real function call in the reasoning loop, not prompt text. |
| Repair | One controlled repair attempt on JSON parse or schema failure, then explicit `error`. | Bounded cost and latency; failures are visible, not hidden. |
| Grounding | Claim-level checks: chunk must exist in retrieved set, numbers must appear in cited chunk, content-word overlap ≥ threshold, ICD-like codes must appear in cited chunk text (tool output is not evidence). | Deterministic and auditable. |
| Confidence | Heuristic grounding score, explicitly labelled not a calibrated probability. | Avoids implying clinical calibration. |
| Human review | `human_review_required` is always `true` in this demo, with `review_reasons` explaining why. | Demo system, healthcare context. |

## 3. Phases and acceptance criteria

**Phase 2 — Backend.** Ingestion (PDF/TXT), chunking, retrieval with threshold, guardrails, mock ICD-10 tool, LLM adapters, pipeline with repair, SQLite history, FastAPI.
- AC: every module has unit tests that run with `pytest`.
- AC: a query returns a schema-valid `QueryResponse` with citations whose excerpts are verbatim substrings of stored chunks.
- AC: a query with no chunk above threshold returns `insufficient_evidence` without calling the LLM.

**Phase 3 — Frontend.** Streamlit: Document Library, Query Workspace (evidence → answer → inspector), Evaluation dashboard, Execution History.
- AC: every button calls the FastAPI backend and displays real results.

**Phase 4 — Evaluation and hardening.**
- AC: `python scripts/run_eval.py` runs 10 cases and writes `eval/results/latest.json` and `docs/EVAL_REPORT.md`.
- AC: failures are reported as they are; the metrics are not tuned to hide them.
- AC: malformed JSON, unexpected field, tool timeout, rate limit, and injection scenarios are each exercised by a test or an eval case.

**Phase 5 — Submission.** README, architecture note, prompt versions V1/V2, Task 2 answers, demo script, architecture diagram.

## 4. Known gaps that remain after this plan

- No live LLM run has been made in this environment. Any latency or token figure for a live provider is an estimate and is labelled as such.
- Prompt V1 vs V2 can only be compared with a live model; the mock ignores prompt text.
- The evaluation set is small (10 cases) and was written alongside the corpus, so it can overstate generalisation.

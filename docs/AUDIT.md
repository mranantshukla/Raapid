# Product Audit and Gap Analysis

Baseline: commit `048f889` on `claude/focused-faraday-q8ih1h`. Inspected by reading the repository (`app/`, `tests/`, `eval/`, `api/index.py`, `vercel.json`) and by running the test suite (84 passing) and browser checks of the web app at `/app` and the Streamlit UI.

Status key: **Verified** = implemented and exercised by a test or browser run. **Implemented, unverified** = code exists but no test or run covers it. **Partial** = some of the requirement exists. **Missing** = not present. **Blocked** = needs something outside this repository (credentials, a provider account, a database service).

## 1. Must-have features (P0)

| Feature | Status | Location | Gap and required improvement | Acceptance criteria |
|---|---|---|---|---|
| PDF and TXT ingestion with page metadata | Verified | `app/ingestion.py`, `tests/test_ingestion.py` | None for the MVP | Upload returns chunk count, page references present |
| Drag-and-drop, browse, multi-file upload | Verified | `app/web/index.html` (`#drop`, queue) | Streamlit uploader is single-select | Three files queued, each reaches `ingested` |
| Per-file status and retry | Verified | queue + `ingestItem` | Byte-level progress missing (status only) | Failed file shows reason and Retry |
| Preloaded synthetic documents | Verified | `corpus/`, `POST /corpus/sample` | Re-load now safe (fixed in `c025223`) | Second load succeeds, 8 documents |
| Re-ingestion of the same document | Verified | `store.save_document`, `tests/test_reingest.py` | Previously failed with UNIQUE error; fixed | Re-upload replaces chunks |
| Document version history | Missing | none | Only content-addressed replacement exists; no history of prior versions | Each re-ingest with changed content keeps the previous version listed |
| URL ingestion | Missing | none | Needs an allow-list, size limit and SSRF protection; not built deliberately | n/a for MVP |
| Document preview and chunk explorer | Partial | web `openDoc`, Streamlit Library | No split-screen extracted-text viewer; search within document missing | Select a chunk and see it highlighted in full text |
| Text extraction, chunking, chunk IDs | Verified | `app/ingestion.py`, chunk tests | None | Chunk IDs unique and sequential |
| Embeddings and vector retrieval | Partial | `app/retrieval.py` | Hashed TF-IDF (lexical), not semantic. Optional Sentence Transformers path implemented but never executed | Paraphrase test with shared-word-free query |
| Top-K and threshold configuration | Verified | per-query options, `tests/test_features.py` | Global defaults are environment variables | Top-K 1 returns one chunk |
| Evidence sanitisation | Verified | `app/guardrails.py`, eval E10 | Pattern-based; paraphrased injection may pass | Injection sentences absent from model input |
| LLM provider configuration | Verified (mock) / Implemented, unverified (live) | `app/llm/`, Model Settings | No live provider run in this environment | Live run needs a key from the user's own account |
| ICD-10 tool as a real callable | Verified | `app/tools.py`, `tests/test_tools_and_llm.py` | Mock table only (subset) | Tool result appears in `tool_calls` with status |
| Structured output via Pydantic | Verified | `app/models.py` (`extra="forbid"`) | None | Unknown field rejected |
| Controlled retry and JSON repair | Verified | `app/pipeline.py`, tests | One attempt only, by design | Malformed JSON repaired, double failure errors |
| Refusal of unsupported questions | Verified | eval E03, E08 | None | Refusal with no model call when retrieval empty |
| Original model outputs preserved | Verified | append-only reviews, `tests/test_features.py` | Retry adds attempts; originals are not stored separately from the run record | Runs never overwritten |
| Execution history | Verified | `app/store.py`, History page | No pagination, server-side search missing (client filter only) | Filter by text |
| Mock inference labelled | Verified | banners, `is_mock` field, `mock-extractive-v1` model name | None | Every response shows mock label |

## 2. Performance and engineering (P1)

| Feature | Status | Location | Gap | Acceptance |
|---|---|---|---|---|
| Embedding caching | Missing | index rebuilt in memory on every ingest | Re-embeds the full corpus on each change and on each cold start | Cache hit on unchanged chunk text |
| Response caching | Missing | none | Deliberately not added: a cached answer would hide a changed corpus or config | n/a |
| Async processing and controlled concurrency | Partial | ThreadPoolExecutor for tools only | Ingestion and queries are synchronous | Concurrent queries do not block each other |
| API timeouts and exponential backoff | Verified | `openai_compat.py`, timeout tests | Backoff only for 429 and 5xx | Retry count observed in tests |
| Rate limiting | Missing | none | Needed for public exposure | 429 after N requests per window |
| Structured logging | Missing | trace stored per run only; no log output | Need one structured line per query | JSON line with query_id, status, latency |
| Database persistence | Partial | SQLite | On Vercel the database is in `/tmp` and resets on cold start (see §10) | Persistence verified locally; not verified on Vercel |
| Error observability | Partial | error codes on responses | No aggregation or alerting | Error count by code available |
| Health checks | Partial | `GET /health` | Does not check that the database is writable | Health reports store status |
| Environment-based configuration | Verified | `app/config.py`, `.env.example` | None | Settings change behaviour |
| Modular code | Verified | `app/` layout | `app/web/index.html` is a 900-line single file | Acceptable for MVP; document |
| Token usage and cost estimation | Partial | token counters per run; cost not computed | Estimate needs a price table from the user | Estimated cost shown with basis |
| Retrieval, LLM, end-to-end, tool latency | Verified | `latency_ms` on every response | None | Stages sum to total |
| Cache hit rate | Missing | none | Requires caching first | n/a |

## 3. Product delighters (P2)

| Feature | Status | Notes |
|---|---|---|
| Retrieval inspector | Verified | Retrieval page, `POST /retrieval/inspect` |
| AI Lab, two configurations | Verified | Compares evidence, answers, claims, latency. Not token or cost side by side yet |
| Live execution timeline | Verified | Shown per result |
| Break the AI (fault simulation) | Partial | Four faults; see §5 |
| Evaluation history | Missing | Only the latest report is kept |
| Downloadable evaluation report | Partial | JSON download on runs; no report download in the Evaluation view |
| Light, dark, system appearance | Verified | Persisted per browser |
| Analytics dashboards, cost trends, pipeline replay | Missing | Not planned for MVP |

## 4. Guardrails and safety

| Control | Status | Notes |
|---|---|---|
| Evidence-only generation | Verified | Claim checks against cited chunk |
| Citation enforcement and verbatim excerpts | Verified | Eval E09; citation verbatim rate 100% in mock run |
| Unsupported-answer refusal | Verified | E03, E08 |
| Partial-evidence identification | Verified | E05 |
| Contradiction detection | Partial | Value-conflict detection by unit only |
| Prompt-injection protection | Partial | Pattern-based removal; not a complete defence |
| PII detection and safeguards | Partial | Regex for MRN, SSN, phone, email, DOB, record IDs; not names or free text |
| Tool input and output validation | Verified | Code format check; invalid arguments return error |
| Schema enforcement | Verified | Strict models |
| Human-review requirement | Partial | Always flagged; decisions logged; no real approval workflow (labelled as local) |
| Invalid-citation detection | Verified | Unknown chunk IDs dropped; no fault mode yet |

## 5. Controls and reversibility

| Control | Status | Notes |
|---|---|---|
| Configurable threshold, Top-K, prompt version, claim overlap | Verified | Per question |
| Configurable review threshold | Missing | Review is always required |
| Model selection | Partial | Model settings page; public deployment locked |
| Tool execution permissions | Missing | Tool is always enabled |
| Retry limits, timeout controls | Verified | Environment variables |
| Debug logging | Missing | |
| Preserve previous prompt versions | Verified | v1 and v2 both kept in code |
| Roll back configurations | Partial | Reset to server default; no configuration history |
| Confirm destructive operations | Verified | Delete confirmation |
| Cancel in-flight operations | Missing | |
| Document version history | Missing | See §1 |
| Reset-to-default | Verified | Local preferences; server config via DELETE /llm/config |
| Failure simulation | Partial | See §6 |

## 6. Failure simulation

| Scenario | Status | Notes |
|---|---|---|
| Empty retrieval | Verified via query | Triggered by an unrelated question |
| Low-relevance retrieval | Verified via query | Threshold tests |
| Conflicting documents | Verified | E04 |
| Malformed JSON | Verified | `malformed_json` fault |
| Missing or extra JSON fields | Verified | `unexpected_field` fault |
| Invalid citations | Missing as a fault | Covered by a unit test only |
| Tool timeout | Verified | `tool_delay_s` fault |
| Tool failure | Partial | Invalid-argument path tested; no injected failure |
| LLM API timeout | Missing as a fault | Adapter timeout tested with a mock transport |
| Rate limiting | Verified | `rate_limit` fault |
| Prompt injection | Verified | E10 |
| Recovery recorded in history | Verified | Faulted runs stored like any other run |
| Fault injection disabled in normal mode | Verified | `ALLOW_FAULT_INJECTION`; public deployment off |

## 7. UI and UX (web app at `/app`)

| Area | Status | Gap |
|---|---|---|
| Home: status, document count, evaluation status, recent executions, model availability | Partial | Query count and recent executions not shown |
| Query workspace: evidence first, citations, excerpts, missing info, tool details, validation, review, JSON export | Verified | Conversational history within a session is a list of attempts, not a chat |
| Document library | Partial | Search and filter missing; no version history |
| Retrieval inspector | Verified | No "reasons for exclusion" beyond threshold counts |
| AI Lab | Partial | Token consumption and cost not side by side; no retrieval-strategy or model comparison beyond the configured model |
| Evaluation Centre | Partial | Run individual test missing; run all present; no history; no downloadable report |
| Execution history | Partial | Export per run; no bulk export; no filters beyond text |
| Settings | Partial | Not organised into the eight requested groups |
| Themes (system, light, dark) | Verified | Browser-tested |
| Collapsible sidebar | Missing | The web app uses a top navigation bar |
| Skeleton loaders, toasts, confirmation dialogs | Verified | |
| Searchable tables | Partial | History only |
| Keyboard navigation | Partial | `/` and Ctrl+Enter; not audited against WCAG |

## 8. Testing and documentation

| Item | Status | Notes |
|---|---|---|
| Automated tests | Verified | 84 tests across ingestion, guardrails, retrieval, tools, LLM adapters, pipeline, API, evaluation gate |
| Deterministic evaluation (10 cases) | Verified | Mock mode only |
| Qualitative LLM judge | Implemented, unverified | Requires a live provider |
| Human-reviewed clinical correctness | Missing | Not possible without clinical reviewers |
| Browser tests | Partial | Ad-hoc scripts in the sandbox, not in the repository |
| README, architecture, prompts, Task 2, demo script, readiness review | Verified | Present in `docs/` |

## 9. Priority decisions for this pass

Implement now (P0/P1, concrete, testable without external services):
1. Structured JSON logging per query, with redaction.
2. Cost and token estimation, using a configurable price table. Unpriced by default, so no cost figure is shown unless the user provides prices.
3. Two missing failure simulations: LLM timeout and invalid citation.
4. Rate limiting on the query endpoint, per process.
5. Evaluation history stored in the database, with a list endpoint.
6. Health check that verifies database access.

Deliberately not implemented in this pass, with reasons: URL ingestion (SSRF risk needs its own design), response caching (would hide corpus or configuration changes), streaming (mock responses are not streamed, so it would be fake), semantic retrieval strategies beyond the existing optional path (no provider to test against), and a real reviewer approval workflow (not compliant as built).

## 10. Deployment audit (Vercel)

- **Persistent storage:** Not durable. The SQLite file is in `/tmp`, which Vercel clears on cold starts. Uploaded documents and execution history are therefore lost when the function is recycled. Durable storage needs an external database.
- **Long-running document processing:** Ingestion is synchronous and small-file only (10 MB limit). Large documents would exceed serverless time limits.
- **Secure API key management:** Model keys entered in the UI are held in memory per instance. On the public deployment the setting is disabled, so no key is stored there. Environment variables are the production route and have not been configured on Vercel.
- **Actual LLM execution:** Not verified on Vercel. The deployment runs the mock.
- **Concurrent users:** Each serverless instance has its own index and database. Users can see different data depending on which instance serves them.
- **Execution history persistence:** Not durable (see first point).
- **Access:** Vercel Authentication protects the deployment. The application itself has no authentication.

Conclusion: Vercel is adequate for a demonstration of the interface and the mock pipeline. It is not adequate for persistent history, real document workloads, or real model keys without an external database and secret store.

## 11. Results of this pass

Implemented and verified (tests in `tests/test_hardening.py`, browser checks against the local server):

| Item | Change | Verified by |
|---|---|---|
| Structured logging | One JSON line per completed query, rate limit hit and evaluation (`app/observability.py`). Query text is not logged; only identifiers, status, codes, counts and timings | `test_structured_log_records_metadata_but_not_query_text` |
| Cost and token estimate | `cost_estimate` on every response. Mock: $0 with basis stated. Live: only when `LLM_PRICE_INPUT_PER_MTOK` and `LLM_PRICE_OUTPUT_PER_MTOK` are set; otherwise reported as unpriced | three cost tests; Ask inspector and AI Lab show it |
| Rate limiting | Sliding window per client IP on `/query`, `/retrieval/inspect`, `/evaluations`; 429 with `Retry-After`. Per process only | `test_api_returns_429_with_retry_after`, window unit test |
| Failure simulation | Added `llm_timeout` (controlled error) and `invalid_citation` (claim dropped, fabricated ID never shown). Both in the API allow-list, Break-the-AI controls and Streamlit | `test_llm_timeout_is_a_controlled_error`, `test_invalid_citation_is_dropped_and_never_cited`, browser check |
| Evaluation history | Each run stored in the database with a list and detail endpoint, and shown on the Evaluation page | `test_evaluation_history_is_stored_and_retrievable`, browser check (fixed: history did not refresh after a run) |
| Health check | `/health` now reports database reachability, evaluation count and rate-limit setting; `status` is `degraded` if the database is unreadable | `test_health_reports_database_status` |

Results: 94 automated tests pass (84 before this pass, 10 added). Browser regression flow: all checks pass.

Still missing after this pass (not claimed as done): document version history, URL ingestion, byte-level upload progress, streaming, embedding cache, retrieval strategies beyond lexical, multi-model comparison beyond the configured model, token and cost side by side in AI Lab beyond the per-row figures shown, a real reviewer approval workflow, per-user authentication, durable storage on Vercel, cancellation of in-flight queries, and tool permission controls. Each is listed in §1–§7 with its status.

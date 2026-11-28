# Feature Tracker

Status key: **Done** = built and exercised in a browser or test. **Partial** = some of the feature exists; the gap is listed. **Not built** = not implemented, and deliberately so unless noted. Nothing marked Done relies on a placeholder screen.

Verification: 84 automated tests (`python -m pytest -q`), plus browser runs of every view against the local server, including upload, review, retry, inspector, AI Lab, theme, and history filter.

## P0 · Must-have

| Feature | Status | Where / notes |
|---|---|---|
| Drag-and-drop and browse upload (PDF, TXT) | Done | Documents · drop zone and file picker |
| Multiple file upload with per-file status | Done | Queue shows queued, uploading, ingested, failed; failure reason shown |
| Retry failed upload | Done | Retry button per failed file |
| Byte-level upload progress | Not built | Status only, no byte progress bar |
| URL ingestion | Not built | Would need a fetch allow-list and document validation |
| Sample corpus, one click | Done | Idempotent: loading twice no longer errors (bug fixed this round) |
| Re-ingestion of changed or repeated documents | Partial | Same content replaces its chunks. No version history or change preview |
| Document preview, metadata, chunk explorer | Partial | Metadata and chunk list. Not a split-screen viewer |
| Delete with confirmation | Done | Cancelling the dialog leaves the document in place |
| Text extraction, chunking, chunk IDs | Done | Page references kept for PDF |
| Vector retrieval with score, Top-K and threshold | Done | Per question in Ask and AI Lab |
| Retrieval inspector (exact model input) | Done | Retrieval · shows context, removed sentences, system prompt, user message. Never calls the model |
| Natural-language query workspace | Done | Ask |
| Query history | Done | History, with text filter |
| Streaming response | Not built | Responses are returned whole |
| Evidence-grounded answers, inline citations, verbatim excerpts | Done | |
| Multi-document answers | Done | Eval case E02 |
| Insufficient-evidence refusal and partial-evidence report | Done | Eval E03, E05, E08 |
| Confidence indicator (labelled as heuristic) | Done | Not calibrated; stated on every result |
| Human review flag | Done | Always set; see review below |
| ICD-10 tool call with arguments, output, timeout | Done | Tool calls section of each result |
| Pydantic schema, JSON validation, one repair | Done | Validation report shows parse errors and repairs |
| Export JSON | Done | Download JSON on each result, and on each history run |
| Evaluation suite, pass/fail, report | Done | Evaluation view. Report download is JSON only from the UI |
| Expected-vs-actual comparison | Partial | Pass/fail with failed-check names. No per-field diff |
| Execution history and audit trail | Done | Stores retrieval, tools, prompt and model, validation, timings. Expandable rows not built |
| Human review workflow | Partial | Approve, reject, needs correction, evidence insufficient, notes. Append-only log. Not a compliant approval process, and labelled as such. No reviewer identity or flag-conflicting-documents action |

## P1 · Performance and engineering

| Feature | Status | Notes |
|---|---|---|
| Hybrid search, reranking, metadata filters, query rewriting, duplicate detection, retrieval cache | Not built | Lexical retrieval only |
| Configurable chunk size and overlap | Partial | Environment variables, not in the UI |
| Model selection | Partial | Model settings page (local). Public deployment is read-only |
| Prompt versions and comparison | Partial | v1 and v2 selectable per question. Prompt has no effect in mock mode, and the UI says so |
| Temperature, max output tokens | Not built | Mock ignores both; not exposed |
| Token usage, latency | Done for latency; partial for tokens | Tokens are 0 in mock mode |
| Cost estimation | Not built | |
| Controlled retries with backoff, timeout handling | Done | Rate-limit and server-error retries in the provider adapter |
| Circuit breaker, rate limiting, background jobs, concurrency config | Not built | |
| Structured application logs | Not built | Execution trace is stored per run instead |
| Health endpoint, environment configuration | Done | |
| Eval: retrieval hit, citation precision and recall, unsupported-claim rate, refusal accuracy, schema compliance, tool success, latency percentiles | Done | Precision and recall @K not built |

## P2 · Delighters

| Feature | Status | Notes |
|---|---|---|
| AI Lab: two configurations side by side | Done | Compares retrieved chunks, answers, claims, latency. Chunk size and overlap not in the lab |
| Live execution timeline | Done | Shown for every result |
| Follow-up questions, query suggestions, AI summaries | Not built | |
| Evidence comparison, document comparison and version diff, timeline, entity extraction, summarisation, in-document search | Not built | |
| Contradiction detection | Partial | Flags conflicting values for the same unit across documents |
| Pipeline visualisation, error and usage analytics, cost trends, performance trends | Not built | |
| Break the AI mode (fault injection) | Done locally | Disabled on the public deployment, and the UI says so |
| One-click demo mode with full workspace reset | Partial | Sample corpus loads; there is no full reset |
| Pipeline replay | Not built | Retry re-runs the question; it does not replay stages |
| Command bar, global shortcuts | Partial | `/` focuses the question, Ctrl+Enter submits |
| Light, dark and system appearance | Done | Default is system; choice is stored in the browser only |
| Toasts, skeleton loading, empty states, responsive layout | Done | Layout checked at desktop width; mobile not separately tested |
| Copy-to-clipboard, saved queries, recently opened documents, collapsible navigation | Not built | |

## Guardrails, controls and reversibility (cross-cutting)

| Control | Status | Notes |
|---|---|---|
| Evidence-only generation, citation enforcement, empty-retrieval refusal, unknown-patient guard | Done | Always on, shown as **enforced** in Settings |
| Prompt-injection removal, tool result is not evidence, schema enforcement | Done | Always on |
| PII redaction in stored history | Done (demonstration-grade) | Regex only; names and free text are not covered |
| Retrieval threshold, Top-K, prompt version, claim overlap | Done | Per question; shown as **configurable** |
| Confidence threshold that changes review routing | Not built | Review is always required |
| Human review states (AI generated, pending, decided) | Partial | Pending is implicit: every answer starts unreviewed |
| Original AI output never overwritten | Done | Review decisions are appended. Retry adds an attempt and keeps the original |
| Retry preserves original, prior attempts kept | Done | Attempts stack on the Ask page |
| Confirmation on destructive actions | Done for delete | Other actions have no undo |
| Undo, cancel in-flight query, rollback of prompt or config, config history | Not built | |
| Per-user access control, rate limits, tool permissions | Not built | Public deployment sits behind Vercel Authentication |
| Automatic clinical or payer submission | Deliberately not built | |

## Interview priorities, as built

1. Evidence-first workspace with clickable citations: **Done**
2. Retrieval inspector showing exactly what the model receives: **Done**
3. AI Lab comparing configurations: **Done** (two configurations, not three columns)
4. Failure simulation showing guardrails: **Done locally**, disabled on the public deployment
5. Execution timeline from ingestion to validated output: **Partial**. Timeline covers the query pipeline, not ingestion

# Strict Technical Review: Readiness Against the Assignment

Written as if from a skeptical RAAPID interviewer, assessing the build against the assignment brief. Ratings are for the state of the repository at submission.

## Verdict

**Ready for a technical discussion and a live demonstration. Not ready for any real clinical or payer data.**

The engineering controls around the model are real and tested: grounding, schema enforcement, controlled failures, injection defence, identifier checks, and history. The model itself has never been run. Any claim about answer quality, latency, or cost on a real model would be unsupported today.

## Requirement-by-requirement

| Requirement | Status | Evidence | Gap |
|---|---|---|---|
| Ingest 5–10 synthetic documents | Met | 8 documents (7 TXT, 1 PDF), one with page references | No OCR; scanned PDFs are rejected with an explicit error |
| Retrieve relevant chunks only | Met, with limits | Threshold, top-k, identifier check, 70 tests | Lexical retrieval misses paraphrase; the abbreviation list is hand-written |
| Answer strictly from context with citations | Met | Verbatim excerpts checked on every eval case (100%); unknown chunk IDs dropped | Claim-overlap check (50%) may drop correct paraphrases |
| Call at least one tool | Met | `lookup_icd10` in the loop, with timeout, status and arguments recorded | Mock table only; not authoritative |
| Schema-enforced JSON output | Met | Strict Pydantic models (`extra="forbid"`), response model enforced | `finish_reason` not read; a truncated output is handled as a generic parse error |
| Chunking strategy with reasoning | Met | `docs/ARCHITECTURE.md` §2 | Context-window plan for whole-chart questions is described, not built |
| Grounding (no parametric answers) | Partly demonstrated | Refusal before generation; claim checks | Cannot prove the model does not use parametric knowledge without a live run |
| Prompt design artifacts (v1→v2) | Met as artifacts | `app/prompts.py`, `docs/PROMPTS.md` | The v1 vs v2 comparison has not been measured; mock ignores prompts |
| Error handling for ≥2 failure modes | Exceeded | Tool timeout, rate limit, malformed JSON, unexpected field, repair failure, empty retrieval, unknown identifier | Only the mock path was exercised for the provider failures |
| Eval set of 5–10 cases with pass/fail | Met | 10 cases, deterministic checks, JSON and Markdown reports | Co-designed with the corpus; some fixes tuned on the same cases |
| Refusal and flag when unsupported | Met | Insufficient-evidence path, `human_review_required` always true | Refusal on model-reported insufficiency relies on the model's judgement |
| Confidence / missing-information signal | Met, weakly | Heuristic score capped at 0.95, labelled, plus missing-information list | Not calibrated; a reviewer should not treat it as a probability |
| Human-in-the-loop note | Met | `docs/ARCHITECTURE.md` §5 | — |
| PHI/PII note | Met | `docs/ARCHITECTURE.md` §6 | Regex redaction is demonstration-grade; names and free-text PHI are not covered |
| Token cost, latency, scaling | Partly | Mock latency measured; cost arithmetic in Task 2 with stated assumptions | No real token counts; provider prices are illustrative |
| Live end-to-end demo including a refusal | Met in mock mode | Demo script and sample runs (`docs/SAMPLE_RUNS.md`) | Mock, not a live model |
| Architecture diagram | Met | Mermaid diagram in `docs/ARCHITECTURE.md` | Not exported as an image |
| Task 2 answers | Met | `docs/TASK2_RESPONSE.md` | Cost figures depend on assumed prices |

## What an interviewer would press on

1. **"Have you run this against a real model?"** No. The adapter is tested against a mock HTTP transport only. I would not claim anything about live accuracy until a run with the recorded model ID and date exists.
2. **"Your eval passes 10/10. Is that real?"** It is a regression gate. The first run passed 5 of 10. I fixed real bugs (a silent field drop, an abbreviation gap, missed conflicts, an injection sentence that survived), and one mock ranking change was tuned against a case in the set. The number is optimistic, and I say so in the report.
3. **"Why does E10 retrieve the injection memo but cite only the clinic notes?"** The memo is retrieved and its instruction sentences are removed (`prompt_injection_removed`). The mock then ranks the clinic notes higher for this question, so it does not cite the memo. That is acceptable, but a live model could cite the memo's factual sentence, and the injection test does not prove it would avoid doing so.
4. **"Your mock is an extractive ranker. How is that a grounding test?"** It is a deterministic stand-in that produces citable output. The grounding checks run on whatever a model returns, so they are testable without one. They do not test whether a real model stays grounded.
5. **"Confidence is a weighted sum. Why should anyone trust it?"** They should not treat it as a probability. It orders responses for review, nothing more. Calibrating it needs labelled outcomes.
6. **"Lexical retrieval in healthcare?"** It is a placeholder. The recommended path is validated embeddings, with recall measured on adjudicated queries before any use.
7. **"Is the API safe to expose?"** No. There is no authentication, and fault injection is on by default for the demo. `ALLOW_FAULT_INJECTION=false` is required outside a demo.
8. **"Your PHI redaction is regex. What does it miss?"** Names, addresses, free-text dates, many identifier formats, and anything in a chunk sent to the model, which is only partly redacted (the query, not the chunks).

## Known weaknesses I would fix first

- Read `finish_reason` and handle truncation explicitly.
- Run a live evaluation with prompts V1 and V2, and record the results side by side.
- Add an authentication layer and move storage out of SQLite.
- Replace the prompt-injection pattern list with a classifier and test it on adversarial paraphrases.
- Extend the eval set to at least 50 cases, written by someone other than the author of the corpus.
- Make the tool-call path collapse to one model call, which the cost analysis identifies as the highest-leverage change.

## Scores (self-assessment, out of 5)

| Dimension | Score | Reason |
|---|---|---|
| Correctness of grounding controls | 4 | Deterministic, tested, with a few known gaps |
| Reliability and failure handling | 4 | Controlled errors on every tested path; the mock path only for provider failures |
| Evaluation rigour | 2 | Regression gate only; no live run; small co-designed set |
| Retrieval quality | 2 | Lexical, small lexicon |
| Product and demonstrability | 4 | Working UI, sample runs, scripted demo |
| Healthcare and compliance awareness | 3 | Human oversight and PHI written up; not implemented end to end |
| Production readiness | 1 | No auth, no live model, no BAA, SQLite |

# Task 2: Written Responses

References to "the build" point to the Task 1 implementation in this repository. See `docs/ARCHITECTURE.md`.

---

## 1. Debug it

**Failure walked through: a truncated payload in the parse path.**

`parse_llm_answer()` in `app/pipeline.py` strips code fences, calls `json.loads`, and validates with `LLMAnswer`. In production the model's output can be cut off at the token limit:

```text
{"status": "answered", "claims": [{"text": "Metformin 500 mg by mouth twice daily was continued.", "kind": "fact", "chunk_ids": ["9ad0e4e4a113:001
```

`json.loads` raises `Malformed JSON at position N: Unterminated string`. The pipeline then does four things: records a `validation_failed` trace event with the first 300 characters of raw output, adds `repair_used` to the review reasons, sends one repair request with the error text, and returns a controlled `schema_validation_failed` error if the second attempt also fails. Repair-rate and error-code dashboards would show a spike here first.

**Detection.** The current eval reports schema pass rate and repairs triggered. In production I would alert on repair rate per hour, and on the proportion of responses with `finish_reason == "length"`. I should be honest: the OpenAI-compatible adapter does not yet read `finish_reason`. It is the first thing I would add. Without it, a truncated response looks like a generic parse error, when it is really a token-budget problem.

**Immediate fix.** Read `finish_reason`. If it is `length`, do not repair. Re-issue once with a larger `max_tokens`, or reject with a specific error code. A repair prompt cannot recover content the model never produced, and repeating the full context doubles the cost of the failure.

**Underlying design flaw.** The model's output was treated as free text that must be reconstructed after the fact, and the response budget was not sized to the schema. The schema was also loose: unknown fields were ignored. This allowed a second, quieter bug to reach production code. The first version of the pipeline passed `review=` and `missing=` to a response model that expected `review_reasons=` and `missing_information=`. Pydantic dropped the unknown keys silently, so review reasons and missing information were always empty. Two evaluation cases caught it, because they asserted on those fields.

**Fixes made.**
- The response model now uses `extra="forbid"`, so an unexpected key raises an error instead of disappearing.
- The model-facing schema also uses `extra="forbid"`. A test injects a `confidence` field into a model response, and the pipeline rejects and repairs it.
- The model emits only claims and chunk IDs. Citations, excerpts, confidence and review routing are computed by code. A truncated or padded model response cannot change the citation or confidence logic.

---

## 2. RAG vs. long-context vs. fine-tuning for HCC risk adjustment

These three are not alternatives to each other so much as tools for different questions.

**Fine-tuning** is the wrong tool for knowledge that changes. HCC model versions, condition mappings and payer rules change on a schedule. A fine-tuned model holds those facts in its weights, cannot cite them, and goes stale. I would fine-tune only for a narrow, stable task with a large adjudicated label set, for example a classifier that decides whether a sentence is a diagnosis statement. Even then, the classifier's output should be treated as a candidate and verified against text.

**Long-context** fits per-chart reasoning. A single year of notes for one patient can be tens of thousands of tokens. Questions such as "was this condition documented at a qualifying face-to-face encounter this calendar year?" require reading every encounter, and retrieval can miss the one that matters. Long context is simpler to build and avoids that retrieval miss. Its costs are higher per call, reliability drops for facts buried in the middle of a long prompt, and citations must be done by page or encounter ID rather than sentence.

**RAG** fits the policy and guideline corpus. Payer policies and coding guidance are long, versioned, revised often, and must be cited to a section. Retrieval gives exactly that, with a stable ID for every passage. RAG is weakest on charts: a retrieval miss is a missed diagnosis, which is a false negative that reduces risk-adjusted payment and is hard to see.

**My recommendation for RAAPID.** Use RAG for the guideline and policy corpus, and whole-chart processing for patient-level determinations. Where a chart is short enough, use long context with structured output. Put deterministic checks on top: every suggested code must trace to an encounter and to a guideline passage, and any conflicting documentation goes to a coder.

**What would change this.**
- **Corpus size and churn.** More payer policies and more frequent updates strengthen the case for RAG with versioned indexes.
- **Chart length.** If most charts fit in a single context window at acceptable cost, long-context per chart becomes the default, and RAG only handles guidelines.
- **Accuracy requirements.** If recall on chart evidence must exceed a threshold that retrieval cannot meet, retrieval should be used only for candidate generation, with full-chart verification.
- **Labelled data.** With tens of thousands of adjudicated examples and a stable taxonomy, a fine-tuned classifier could replace part of the pipeline for cost and latency. Until then, fine-tuning is premature.
- **Provider changes.** Cheaper caching or larger windows shift the cost balance between long context and retrieval.

---

## 3. Cost and latency estimate

**Stated workflow:** 50,000 chart summaries per month, about 2,000 tokens of context each, one LLM call plus one tool call per document.

**Assumptions (illustrative, not a quote):**
- Model tier: a mid-tier model at **$3.00 per million input tokens and $15.00 per million output tokens**, and a small tier at **$0.15 and $0.60**. Verify against the provider's current price list before using any figure.
- Per call: 2,000 context tokens plus 800 tokens of system prompt and schema, so **2,800 input tokens**.
- Output: about **300 tokens** of structured JSON per document.
- Tool result: about 100 tokens returned to the model.

**As built.** The tool call returns to the model, which then produces the structured answer. That is two model calls per document:
- Input per document: 2 × 2,800 + 100 = **5,700 tokens**. Monthly: 50,000 × 5,700 = **285 M tokens**.
- Output per document: about **330 tokens** (300 for the answer, about 30 for the tool request). Monthly: **16.5 M tokens**.
- Mid tier: 285 × $3.00 + 16.5 × $15.00 = $855 + $247.50 = **about $1,100 per month**.
- Small tier: 285 × $0.15 + 16.5 × $0.60 = $42.75 + $9.90 = **about $53 per month**.

**Single-call design.** The lookup is a deterministic table, so it can run in code before one model call. The result is placed in the prompt:
- Input per document: 2,800 + 100 = 2,900 tokens. Monthly: **145 M tokens**. Output stays at **15 M tokens**.
- Mid tier: 145 × $3.00 + 15 × $15.00 = $435 + $225 = **about $660 per month**.
- Small tier: about **$31 per month**.

**Latency (illustrative).** Assume about 2 to 3 seconds per model call for about 300 output tokens on a mid-tier model. The retrieval step and the mock lookup each take milliseconds, and the build measured about 2 ms per query with the mock provider (this excludes model latency). As built, that gives roughly 4 to 6 seconds per document; the single-call design gives roughly 2 to 3 seconds. At 50,000 documents per month, average load is about 70 per hour. Concurrency of 20 workers would finish a month's load in a few hours, subject to provider rate limits.

**Highest-leverage change without hurting accuracy: collapse to one model call.** This cuts input tokens by about half, and the saving is about 40% at the mid tier. It does not reduce accuracy, because the lookup result was never a judgement the model needed to make; it is a deterministic function of the code. Reducing context size would save more, but it would risk the retrieval recall problem described above, so it is the second lever, not the first.

---

## 4. Failure-mode audit

The architecture (Task 1, `docs/ARCHITECTURE.md`) is: identifier check → retrieval with threshold → injection sanitiser → LLM with tool loop → strict schema validation with one repair → per-claim grounding → response. Three failure modes I consider realistic:

**a. A claim that is not in the chart, or a code the chart does not support.** The model writes a plausible sentence or proposes a code it has learned from pretraining, and the sentence is attached to a real citation.
- *Control:* per-claim grounding. Every number and every ICD-like code in a claim must appear in the cited chunk. Tool output does not count as evidence. Failing claims are dropped; if none survive, the query is refused. Tested by `test_fabricated_number_is_dropped_and_all_claims_rejected` and `test_icd_code_from_tool_only_is_not_accepted_as_evidence`.

**b. A correct-looking answer about the wrong patient or the wrong policy version.** The query names a patient or a policy version that is not in the corpus, or two policy versions disagree. Retrieval returns the closest text, which is about a different patient or a superseded rule.
- *Control:* identifiers in the query must exist in the corpus, or the query is refused before retrieval. Conflicting values for the same unit trigger a `retrieval_ambiguity` review, and both values are shown with citations. Tested by `test_unknown_identifier_refuses_to_prevent_wrong_patient_answer` and `test_conflicting_policy_values_flag_ambiguity`.

**c. Silent degradation from provider or tool failures.** A rate limit, timeout, malformed output, or partial tool result produces an answer that looks complete but was built on less than the full process.
- *Control:* typed errors from the adapter (`llm_rate_limited`, `llm_timeout`), bounded retries with backoff, one repair attempt with the error message, and a controlled error when a required tool fails, with no partial answer. A production version would add a circuit breaker and a rate-limit queue, and would count controlled errors as a monitored signal rather than a footnote.

Prompt injection in documents is handled separately (sanitiser plus grounding), and is in the eval set as case E10.

---

## 5. Evaluation approach for suggested HCC codes

"Correct" for an HCC suggestion is a documentation judgement against coding guidelines, not a string match. My approach has three layers.

**Ground truth from certified coders, not from the model.**
- Build a stratified sample of charts, oversampling conditions with high error rates and rare codes.
- Two certified coders independently label each chart: which HCCs are supported, and which excerpt supports each. A third reviewer adjudicates disagreements. Record Cohen's kappa for the pair before adjudication. Low kappa means the rubric is not yet specific enough, and that is a finding in itself.
- Keep a time-based hold-out set. Do not tune the prompt or thresholds against it.

**Separate the measurable parts from the judgement.**
- *Citation and evidence grounding* can be checked automatically: does the cited excerpt exist verbatim, and does it contain the condition? This is what the deterministic checks in this build do. They measure grounding, not coding correctness.
- *Coding correctness* needs the human labels above. Report precision and recall per HCC category, not one average.
- *Hallucination rate* here means the fraction of suggestions whose cited excerpt does not support the suggestion, as judged by the coder panel. It is not the fraction the model "feels" are wrong.

**Calibrate any LLM judge against the humans before using it.** An LLM judge can run on every output for monitoring, but only after it agrees with the adjudicated labels at an acceptable rate on the hold-out set. Recheck agreement on every model or prompt change.

**Weight errors by consequence.** An unsupported HCC suggestion is an overcoding risk, which carries audit and compliance exposure. A missed HCC is undercoding, which costs revenue and care coordination but is not a compliance violation in the same way. Report false positives and false negatives separately, and set the human-review threshold on the false-positive side.

**What this build can and cannot show.** The build's deterministic suite is a regression gate on pipeline behaviour over ten synthetic cases. It cannot establish coding accuracy. It has no HCC taxonomy, no adjudicated charts, and no coder labels. Those are prerequisites for any accuracy claim.

---

## 6. Deployment call

**I would not deploy this build as-is to real users or real data.** It is a demonstration, and several things are missing.

**What is missing before real users.**
- No live model run has been made. The mock is not a model. Every quality claim needs a live evaluation first.
- No authentication, authorisation or audit trail. The API is open.
- Lexical retrieval, not validated semantic retrieval. Paraphrases will be missed.
- Regex-based PHI redaction, which is not sufficient for clinical text.
- No BAA with the cloud host or model provider.
- No clinical or coding validation on adjudicated charts.

**What I would put in place for a tomorrow pilot, if it had to happen.** A read-only pilot on synthetic or de-identified charts, using the build as a research tool. Nothing written back to any system.
- **Hosting.** A private cloud account under a BAA, with the API and UI in a private subnet behind an identity-aware proxy. Move SQLite to a managed Postgres with encryption at rest.
- **Access control.** SSO with role-based access: reviewer, coder, administrator, and auditor. Reviewers see the case queue. Only administrators can change prompts, models or thresholds.
- **Logging and monitoring.** Store, for each query: user ID, timestamp, retrieved chunk IDs, prompt version, model ID, tool calls, validation outcome and review reasons. Redact identifiers in logs. Dashboards for latency, controlled-error rate, repair rate, refusal rate, unsupported-claim rate, and cost per document. Alert on sudden changes.
- **Versioning and rollback.** Pin the prompt version, model ID, embedding model, chunk settings and corpus version in configuration, and store them with every response. Roll back by changing a single configuration value, not by redeploying. Keep the previous prompt and model available for a defined window.
- **Staged rollout.** Shadow mode first (run the pipeline and record outputs, show nothing to users), then a small reviewed cohort, then wider use. Each stage has an explicit exit criterion based on the evaluation in §5.
- **Kill switch.** A flag that disables answers and leaves retrieval-only browsing, so reviewers can keep working if the model is misbehaving.

**Gates before real data.** A BAA with every provider in the data path; a documented PHI data-flow review; a clinical and coding validation study on several hundred adjudicated charts with pre-registered acceptance thresholds; a security review and penetration test; an incident-response runbook for a bad answer that reached a reviewer or a chart; and written sign-off that a certified coder remains in the loop for every chart change and every payer submission.

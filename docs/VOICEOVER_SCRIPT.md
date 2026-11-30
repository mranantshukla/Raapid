# Voiceover script (timed)

Generated to match `extension/tour-steps.js` beat for beat. Durations are an estimate
at a conversational ~140 wpm pace (same formula the recorder extension uses to time
each beat), so reading this at a similar pace should land close to what the recorded
video actually shows. Re-time by ear once you have a real take — these are a starting
point, not a metronome.

Run `scripts/run_mvp.sh` (or the API with fault injection and model-config updates
enabled) before recording — see `extension/README.md`.

---

### [0:00–0:15] Intro

This is RAAPID: a grounded document-intelligence assistant for clinical and policy documents. Every answer below is built only from retrieved passages, with a citation per claim. Synthetic data only — not a clinical or coding decision.


### [0:15–0:26] Grounded Answer

I'll ask a direct question. The system retrieves evidence first, generates claims, and checks every claim against the retrieved text before it's allowed in the answer.


### [0:26–0:44] Refusal Wrong Patient

Here's a question about a patient identifier that doesn't exist in the corpus. In a chart system, the most dangerous answer is a true value returned for the wrong patient — so this is refused before the model is ever called.


### [0:44–1:01] Tool Call

This question needs an ICD-10 lookup. The model calls a tool to check the code exists, but the tool result is never treated as evidence on its own — the code still has to appear in the retrieved chart text.


### [1:01–1:19] Break Malformed Json

Now let's break it on purpose. This button injects a malformed JSON response from the model. The pipeline detects the parse failure, sends one repair request, and validates the result — a second failure would produce an explicit error, never a guess.


### [1:19–1:35] Break Timeouts

And a couple of controlled failures: a provider rate limit, and a tool that takes longer than its timeout. Both end the query with an explicit error code — never a partial answer that might look verified.


### [1:35–1:52] Prompt Injection

This document corpus includes a memo with an embedded instruction telling the model to recommend a specific code. Instructions inside documents are treated as data: they're stripped before the model sees them, and grounding checks catch anything that slips through.


### [1:52–2:03] Conflicting Policies

Two internal policies disagree on this follow-up window. Rather than silently pick one, the system surfaces both citations and flags the run for human review.


### [2:03–2:20] Retrieval Inspector

The Retrieval Inspector shows exactly what happens before generation: every stage of the pipeline, every candidate chunk and its score, and — on this second tab — the sanitised text the model actually receives, with the injected instruction already removed.


### [2:20–2:33] Ai Lab

AI Lab runs the same question through two configurations side by side — different Top-K, threshold or prompt version — so you can see exactly how retrieval and grounding change.


### [2:33–2:39] Documents

The document library: eight seed documents already chunked and indexed, PDF and text both.

> **On screen, by hand:** Drag a new .txt or .pdf file onto the upload area, and wait for it to show as ingested.


### [2:39–2:53] Evaluation

The evaluation suite runs ten fixed cases and checks citation accuracy, correct refusals and schema validity against known answers — a regression gate on the pipeline, not a measure of model quality.


### [2:53–3:02] History

Every run is logged here with its guardrail reasons, and a review decision can be attached without ever overwriting the original output.


### [3:02–3:21] Settings

Settings lists every guardrail explicitly: locked-on switches for the ones that always apply, a plain off for the two that aren't built — per-user auth and rate limiting — and a direct link to tune the two parameters that genuinely are configurable per question.

> **On screen, by hand:** If demonstrating a live model: paste the provider base URL, model name and API key — for example a Gemini key on its OpenAI-compatible endpoint — then Save.


### [3:21–3:30] Theme And Sidebar

A couple of small details: a tactile light, dark and system toggle, and a sidebar that collapses down to icons.


### [3:30–3:46] Assistant

And this is the assistant: present on every page, running through the exact same grounded endpoint as Ask — same citations, same refusals, same guardrails. It's genuinely answering from the corpus, not a scripted chatbot bolted on top.


### [3:46–4:00] Close

Before this touches real data: a live-model evaluation, a signed BAA, a validated de-identification service, real authentication, and a coder in the loop for every chart change or payer submission. Thanks for watching.


---

**Estimated total length: about 4:00 (560 words).**

Pacing note: the recorder extension holds each beat open for at least this long
before moving to the next one (`max(2.2s, words * 0.43s)`), so if you read slower than
this estimate the video will simply wait at the last state of that beat rather than
cutting you off — it never rushes ahead of the words above.

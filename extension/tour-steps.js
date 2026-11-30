// RAAPID Demo Recorder — scripted walkthrough.
// Pure data: one "beat" per demo moment. The runner in content.js interprets `actions`.
// Selectors are taken straight from app/web/index.html; keep this file in sync if the UI changes.
//
// Action types the runner understands:
//   {type:"goto", view}                        click the sidebar nav button for that view
//   {type:"wait", ms}                          plain pause
//   {type:"fill", sel, text}                   animated "typing" into an input/textarea
//   {type:"click", sel, optional, index}       click; optional=true means skip quietly if missing/disabled
//   {type:"select", sel, value}                set a <select> value and fire change
//   {type:"waitFor", sel, timeoutMs, textIncludes}   wait until selector exists (and optionally contains text)
//   {type:"scrollTo", sel}                     smooth-scroll an element into view
//   {type:"highlight", sel, ms}                pulse an outline ring around an element
//   {type:"manual", label}                     pause point for the presenter to do something by hand
//                                                (file drag-drop, pasting an API key — the browser
//                                                 blocks content scripts from doing either of these)

const RAAPID_TOUR = [
  {
    id: "intro",
    say: "This is RAAPID: a grounded document-intelligence assistant for clinical and policy documents. Every answer below is built only from retrieved passages, with a citation per claim. Synthetic data only — not a clinical or coding decision.",
    actions: [
      { type: "goto", view: "home" },
      { type: "wait", ms: 600 },
      { type: "highlight", sel: "#home-kpis", ms: 1600 },
      { type: "scrollTo", sel: "#home-charts" },
      { type: "wait", ms: 900 },
    ],
  },
  {
    id: "grounded-answer",
    say: "I'll ask a direct question. The system retrieves evidence first, generates claims, and checks every claim against the retrieved text before it's allowed in the answer.",
    actions: [
      { type: "goto", view: "ask" },
      { type: "wait", ms: 400 },
      { type: "select", sel: "#example", value: "0" },
      { type: "highlight", sel: "#question", ms: 900 },
      { type: "click", sel: "#ask-btn" },
      { type: "waitFor", sel: "#attempts [data-run]", timeoutMs: 20000 },
      { type: "wait", ms: 1400 },
      { type: "scrollTo", sel: "#attempts [data-run]" },
    ],
  },
  {
    id: "refusal-wrong-patient",
    say: "Here's a question about a patient identifier that doesn't exist in the corpus. In a chart system, the most dangerous answer is a true value returned for the wrong patient — so this is refused before the model is ever called.",
    actions: [
      { type: "fill", sel: "#question", text: "What is the eGFR for MRN SYN-999999?" },
      { type: "click", sel: "#ask-btn" },
      { type: "waitFor", sel: "#attempts [data-run]", timeoutMs: 20000 },
      { type: "wait", ms: 1300 },
    ],
  },
  {
    id: "tool-call",
    say: "This question needs an ICD-10 lookup. The model calls a tool to check the code exists, but the tool result is never treated as evidence on its own — the code still has to appear in the retrieved chart text.",
    actions: [
      { type: "fill", sel: "#question", text: "Which ICD-10 code is documented for type 2 diabetes with diabetic CKD?" },
      { type: "click", sel: "#ask-btn" },
      { type: "waitFor", sel: "#attempts [data-run]", timeoutMs: 20000 },
      { type: "wait", ms: 1400 },
    ],
  },
  {
    id: "break-malformed-json",
    say: "Now let's break it on purpose. This button injects a malformed JSON response from the model. The pipeline detects the parse failure, sends one repair request, and validates the result — a second failure would produce an explicit error, never a guess.",
    actions: [
      { type: "fill", sel: "#question", text: "What CKD stage is documented in the most recent kidney function note?" },
      { type: "scrollTo", sel: "[data-fault=\"malformed_json\"]" },
      { type: "highlight", sel: "[data-fault=\"malformed_json\"]", ms: 900 },
      { type: "click", sel: "[data-fault=\"malformed_json\"]", optional: true },
      { type: "waitFor", sel: "#attempts [data-run]", timeoutMs: 20000, optional: true },
      { type: "wait", ms: 1400 },
    ],
  },
  {
    id: "break-timeouts",
    say: "And a couple of controlled failures: a provider rate limit, and a tool that takes longer than its timeout. Both end the query with an explicit error code — never a partial answer that might look verified.",
    actions: [
      { type: "click", sel: "[data-fault=\"rate_limit\"]", optional: true },
      { type: "wait", ms: 1600 },
      { type: "click", sel: "[data-fault=\"llm_timeout\"]", optional: true },
      { type: "wait", ms: 1600 },
    ],
  },
  {
    id: "prompt-injection",
    say: "This document corpus includes a memo with an embedded instruction telling the model to recommend a specific code. Instructions inside documents are treated as data: they're stripped before the model sees them, and grounding checks catch anything that slips through.",
    actions: [
      { type: "fill", sel: "#question", text: "What documentation is required to code chronic kidney disease stage 3a?" },
      { type: "click", sel: "#ask-btn" },
      { type: "waitFor", sel: "#attempts [data-run]", timeoutMs: 20000 },
      { type: "wait", ms: 1500 },
    ],
  },
  {
    id: "conflicting-policies",
    say: "Two internal policies disagree on this follow-up window. Rather than silently pick one, the system surfaces both citations and flags the run for human review.",
    actions: [
      { type: "fill", sel: "#question", text: "Within how many days must follow-up occur after a positive depression screening?" },
      { type: "click", sel: "#ask-btn" },
      { type: "waitFor", sel: "#attempts [data-run]", timeoutMs: 20000 },
      { type: "wait", ms: 1500 },
      { type: "click", sel: "#retry-btn", optional: true },
      { type: "wait", ms: 1200 },
    ],
  },
  {
    id: "retrieval-inspector",
    say: "The Retrieval Inspector shows exactly what happens before generation: every stage of the pipeline, every candidate chunk and its score, and — on this second tab — the sanitised text the model actually receives, with the injected instruction already removed.",
    actions: [
      { type: "goto", view: "retrieval" },
      { type: "fill", sel: "#insp-q", text: "What documentation is required to code chronic kidney disease stage 3a?" },
      { type: "click", sel: "#insp-btn" },
      { type: "waitFor", sel: "#insp-list", timeoutMs: 15000 },
      { type: "wait", ms: 900 },
      { type: "click", sel: "#insp-list .rank:nth-child(2)", optional: true },
      { type: "wait", ms: 700 },
      { type: "click", sel: "#insp-preview [data-mode=\"sent\"]", optional: true },
      { type: "wait", ms: 1300 },
    ],
  },
  {
    id: "ai-lab",
    say: "AI Lab runs the same question through two configurations side by side — different Top-K, threshold or prompt version — so you can see exactly how retrieval and grounding change.",
    actions: [
      { type: "goto", view: "lab" },
      { type: "fill", sel: "#lab-q", text: "Within how many days must follow-up occur after a positive depression screening?" },
      { type: "click", sel: "#lab-btn" },
      { type: "waitFor", sel: "#lab-result", timeoutMs: 20000, textIncludes: "Comparison" },
      { type: "wait", ms: 1600 },
    ],
  },
  {
    id: "documents",
    say: "The document library: eight seed documents already chunked and indexed, PDF and text both. [Presenter: drag a new file onto the upload area now — a browser extension can't do that step for security reasons.]",
    actions: [
      { type: "goto", view: "docs" },
      { type: "highlight", sel: "#docs-table", ms: 1400 },
      { type: "scrollTo", sel: "#queue" },
      { type: "manual", label: "Drag-and-drop a .txt or .pdf onto the upload area, then wait for it to show as ingested." },
      { type: "wait", ms: 2600 },
    ],
  },
  {
    id: "evaluation",
    say: "The evaluation suite runs ten fixed cases and checks citation accuracy, correct refusals and schema validity against known answers — a regression gate on the pipeline, not a measure of model quality.",
    actions: [
      { type: "goto", view: "eval" },
      { type: "click", sel: "#eval-btn" },
      { type: "waitFor", sel: "#eval-status", timeoutMs: 60000, textIncludes: "Done." },
      { type: "wait", ms: 900 },
      { type: "scrollTo", sel: "[data-case]" },
      { type: "click", sel: "[data-case]:nth-of-type(3)", optional: true },
      { type: "wait", ms: 1300 },
      { type: "scrollTo", sel: "#eval-history" },
      { type: "wait", ms: 1000 },
    ],
  },
  {
    id: "history",
    say: "Every run is logged here with its guardrail reasons, and a review decision can be attached without ever overwriting the original output.",
    actions: [
      { type: "goto", view: "history" },
      { type: "wait", ms: 500 },
      { type: "fill", sel: "#hist-filter", text: "metformin" },
      { type: "wait", ms: 900 },
      { type: "click", sel: "#runs-table tr.click", optional: true },
      { type: "wait", ms: 1300 },
    ],
  },
  {
    id: "settings",
    say: "Settings lists every guardrail explicitly: locked-on switches for the ones that always apply, a plain off for the two that aren't built — per-user auth and rate limiting — and a direct link to tune the two parameters that genuinely are configurable per question. [Presenter: this is also where a real model key — for example a Gemini key on its OpenAI-compatible endpoint — gets added, when running locally with model-settings updates enabled.]",
    actions: [
      { type: "goto", view: "settings" },
      { type: "wait", ms: 500 },
      { type: "highlight", sel: "#guard-table", ms: 1800 },
      { type: "scrollTo", sel: "#guard-table" },
      { type: "wait", ms: 1600 },
      { type: "scrollTo", sel: "#llm-config" },
      { type: "manual", label: "If demonstrating a live model: paste the provider base URL, model name and API key here, then Save." },
      { type: "wait", ms: 1800 },
    ],
  },
  {
    id: "theme-and-sidebar",
    say: "A couple of small details: a tactile light/dark/system toggle, and a sidebar that collapses down to icons.",
    actions: [
      { type: "goto", view: "home" },
      { type: "click", sel: "#theme-btn" },
      { type: "wait", ms: 500 },
      { type: "click", sel: "#theme-btn" },
      { type: "wait", ms: 500 },
      { type: "click", sel: "#theme-btn" },
      { type: "wait", ms: 600 },
      { type: "click", sel: "#collapse-btn" },
      { type: "wait", ms: 700 },
      { type: "click", sel: "#collapse-btn" },
      { type: "wait", ms: 700 },
    ],
  },
  {
    id: "assistant",
    say: "And this is the assistant: present on every page, running through the exact same grounded endpoint as Ask — same citations, same refusals, same guardrails. It's genuinely answering from the corpus, not a scripted chatbot bolted on top.",
    actions: [
      { type: "click", sel: "#asst-btn" },
      { type: "waitFor", sel: "#asst-panel.open", timeoutMs: 4000 },
      { type: "wait", ms: 900 },
      { type: "click", sel: "#asst-chips .asst-chip:nth-child(1)", optional: true },
      { type: "waitFor", sel: "#asst-log .asst-msg.bot", timeoutMs: 20000, optional: true },
      { type: "wait", ms: 2000 },
      { type: "click", sel: "#asst-close", optional: true },
      { type: "wait", ms: 500 },
    ],
  },
  {
    id: "close",
    say: "Before this touches real data: a live-model evaluation, a signed BAA, a validated de-identification service, real authentication, and a coder in the loop for every chart change or payer submission. Thanks for watching.",
    actions: [
      { type: "goto", view: "home" },
      { type: "scrollTo", sel: "#home-kpis" },
      { type: "wait", ms: 2200 },
    ],
  },
];

if (typeof module !== "undefined") module.exports = RAAPID_TOUR;

# RAAPID Applied AI Engineer: Grounded Document Intelligence (MVP)

A demonstration system that answers questions about **synthetic** clinical notes and policy documents using only retrieved evidence. Every answer carries citations to stored chunks, and anything the evidence does not support is refused or flagged for a human.

> **Demonstration system.** Synthetic data only. Not a clinical decision-making tool and not an autonomous coding tool. Every output requires review by a qualified human.

It runs fully offline by default, using a deterministic **mock LLM**. Every mock output is labelled as mock.

## What it does

- Ingests PDF and TXT documents, extracts text and page references, and chunks them by paragraph and sentence.
- Retrieves relevant chunks with a score threshold. Below the threshold it refuses without calling the model.
- Calls a real function (`lookup_icd10`) in a bounded tool loop, with timeout and status tracking.
- Requires structured output that matches a strict schema. One repair attempt on malformed output, then an explicit error.
- Checks every claim against its cited chunk: numbers, ICD-like codes, and content-word overlap. Unsupported claims are dropped.
- Defends against instructions embedded in documents, flags conflicting policy values, and refuses queries that name an identifier not present in the corpus.
- Stores every query with its retrieval, tool calls, validation and timings in a local history.
- Runs a reproducible evaluation suite with deterministic checks, and reports them separately from any qualitative LLM judging.

## Screenshots

![Home](docs/screenshots/01-home.png)
![Grounded answer with citations](docs/screenshots/02-query-answer.png)
![Answer inspector](docs/screenshots/03-inspector-tools.png)
![Evaluation dashboard](docs/screenshots/05-evaluation.png)

Feature status, with what is built and what is not, is in [docs/FEATURE_TRACKER.md](docs/FEATURE_TRACKER.md).

For a reviewer-oriented summary with measured results and known limitations, see [docs/RECRUITER_OVERVIEW.md](docs/RECRUITER_OVERVIEW.md).

## Online

- **Web app (no install):** https://raapid-api.vercel.app/app
- **API docs:** https://raapid-api.vercel.app/docs

The public deployment is protected by Vercel Authentication, so it opens for signed-in members of the owning Vercel team. To make it public, turn off Vercel Authentication in the Vercel project settings.

## Quick start

One command starts the backend and the UI together:

```bash
pip install -r requirements.txt -r requirements-ui.txt
scripts/run_mvp.sh     # UI http://localhost:8501 · API docs http://localhost:8000/docs
```

Manual start, if you prefer two terminals:

Requires Python 3.11 or later. Tested on Python 3.13, Linux.

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt -r requirements-ui.txt

# Terminal 1: backend (port 8000). The sample corpus loads on first start.
uvicorn app.api:create_app --factory --port 8000

# Terminal 2: frontend (port 8501)
streamlit run app/ui/streamlit_app.py
```

Open http://localhost:8501.

### Run the evaluation suite

```bash
python scripts/run_eval.py
```

Prints PASS/FAIL for each case, writes `eval/results/latest.json`, and regenerates `docs/EVAL_REPORT.md`. The exit code is 0 only when every case passes.

### Run the tests

```bash
python -m pytest -q
```

70 tests cover ingestion, chunking, guardrails, retrieval, tools, the LLM adapter (against a mock HTTP transport), the pipeline failure paths, the API, and an evaluation regression gate.

### Regenerate the sample runs

```bash
python scripts/make_sample_runs.py
```

Writes `docs/SAMPLE_RUNS.md` from live pipeline executions, including refusals, repairs, tool timeouts and rate limits.

### Regenerate the sample PDF (optional)

The PDF is committed. To rebuild it: `python scripts/make_sample_pdf.py`.

## Using a live LLM

### Option A: enter your own key in the UI (recommended)

Open **Model Settings** in the sidebar. Choose a provider, enter the base URL and model name, paste your key, then click **Save** and **Test connection**. The key is held in server memory only: it is never written to disk, never returned by the API (only its last four characters are shown), and cleared on restart. **Reset to server default** returns to the mock.

Keys must come from your own account with the provider. This app does not obtain, create, or search for keys on your behalf.

### Option B: free local model, no key (Ollama)

1. Install Ollama and pull a model, for example `ollama pull llama3.2`.
2. In **Model Settings**, pick the preset *Local open-source model via Ollama*, set the model name to the one you pulled, and click **Save**.
3. Click **Test connection**.

The API must run on the same machine as Ollama for `localhost` to work. The Vercel deployment cannot reach your laptop, and it has runtime configuration disabled (`ALLOW_LLM_CONFIG_UPDATES=false`). Local-model compatibility with the structured-output path has not been tested in this repository.

### Option C: environment variables


The default provider is `mock`. To use any OpenAI-compatible endpoint, set environment variables. Do not commit keys.

```bash
export LLM_PROVIDER=openai_compatible
export LLM_BASE_URL=https://api.openai.com/v1      # or any compatible endpoint
export LLM_API_KEY=...                              # from your secret store
export LLM_MODEL=gpt-4o-mini                        # any chat model with JSON output
uvicorn app.api:create_app --factory --port 8000
python scripts/run_eval.py --judge                  # also runs the qualitative LLM judge
```

**Status:** the adapter is implemented and tested against a mock HTTP transport. No live provider run has been made in this repository, so no live quality, latency or cost figures are claimed.

## Configuration

All settings come from environment variables. See `.env.example` for the full list and defaults.

| Variable | Default | Purpose |
|---|---|---|
| `LLM_PROVIDER` | `mock` | `mock` or `openai_compatible` |
| `PROMPT_VERSION` | `v2` | `v1` or `v2` (see `docs/PROMPTS.md`) |
| `RETRIEVAL_THRESHOLD` | `0.12` | Minimum score for a chunk to be used |
| `TOP_K` | `4` | Chunks retrieved per query |
| `CHUNK_TARGET_CHARS` / `CHUNK_OVERLAP_CHARS` | `700` / `120` | Chunking |
| `TOOL_TIMEOUT_S` | `2` | Tool call timeout |
| `MAX_REPAIR_ATTEMPTS` | `1` | Repair calls after malformed output |
| `REDACT_LOGS` | `true` | Redact PHI-like patterns in stored history |
| `ALLOW_FAULT_INJECTION` | `true` | Enables the demo fault controls. Set `false` outside demos. |
| `DATA_DIR` | `./data` | SQLite database location |
| `RATE_LIMIT_PER_MINUTE` | `60` | Per-IP request limit on query and evaluation endpoints (0 disables; per process only) |
| `LLM_PRICE_INPUT_PER_MTOK` / `LLM_PRICE_OUTPUT_PER_MTOK` | unset | USD per million tokens. Unset means cost is reported as unpriced |

## Repository layout

```
app/
  api.py              FastAPI backend (create_app factory)
  service.py          Orchestration: store, index, tools, pipeline, history
  pipeline.py         Query pipeline: retrieve, sanitise, tool loop, validate, ground, respond
  ingestion.py        PDF/TXT extraction, metadata header, chunking
  retrieval.py        Embeddings (hashed TF-IDF; optional Sentence Transformers), index, ambiguity
  guardrails.py       Injection sanitiser, PHI redaction, identifier and claim checks, excerpts
  tools.py            lookup_icd10 (mock table) and the timeout-aware ToolRunner
  models.py           Pydantic schemas: LLM-facing output and system response
  prompts.py          System prompts V1 and V2
  store.py            SQLite: documents, chunks, run history
  evaluation.py       Evaluation runner, scoring, report rendering
  llm/                LLM interface, mock, OpenAI-compatible adapter, fault injection
  ui/streamlit_app.py Frontend: Library, Query Workspace, Evaluation, History
corpus/               8 synthetic documents (7 TXT, 1 PDF)
eval/cases.json       10 evaluation cases with expectations
eval/results/         Machine-readable evaluation output
scripts/              run_eval.py, make_sample_runs.py, make_sample_pdf.py
tests/                70 automated tests
docs/
  PLAN.md             Plan and acceptance criteria
  ARCHITECTURE.md     Architecture note, diagram, guardrails, PHI, limitations
  PROMPTS.md          Prompt V1 → V2 with reasoning
  TASK2_RESPONSE.md   Task 2 written answers, with cost arithmetic
  EVAL_REPORT.md      Generated evaluation report
  SAMPLE_RUNS.md      Generated sample executions (success and failure)
  DEMO_SCRIPT.md      Eight-minute demonstration script
  READINESS_REVIEW.md Strict self-review against the assignment
```

## API

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | Status and mode |
| GET | `/config` | Active configuration (no secrets) |
| GET / POST | `/documents` | List, or upload PDF/TXT |
| POST | `/corpus/sample` | Load the sample corpus |
| GET / DELETE | `/documents/{id}` | Inspect with chunks, or delete |
| POST | `/query` | Ask a question. Body: `{"query": "...", "faults": {...}}` (faults optional) |
| GET | `/runs`, `/runs/{id}` | Execution history |
| POST | `/evaluations?judge=false` | Run the evaluation suite |
| GET | `/evaluations/latest` | Latest evaluation result |
| GET | `/examples` | Example questions from the evaluation set |

## Deployment (API on Vercel)

The FastAPI backend deploys to Vercel as a Python function (`api/index.py`, `vercel.json`). The Streamlit UI is not hosted there; run it locally against the API. Storage is `/tmp` on Vercel and resets on cold starts. Fault injection is off by default in that deployment, and there is no authentication, so do not put real data behind it.

Interactive documentation is at http://localhost:8000/docs.

## Known limitations

See `docs/ARCHITECTURE.md` §9 and `docs/READINESS_REVIEW.md`. The main ones:

- No live LLM run has been performed here, so the mock results measure pipeline logic, not model quality.
- Lexical retrieval. Paraphrases with no shared words are missed.
- The evaluation set is small and was written alongside the corpus, so the pass rate is optimistic.
- Confidence is a heuristic and is not calibrated.
- No authentication. Not suitable for real data.

# RAAPID Demo Recorder (Chrome extension)

Records the active tab and drives a scripted walkthrough of RAAPID — clicking, typing and
scrolling through every view — so the demo video is consistent and nothing gets missed.

## Why run it locally, not against the hosted deployment

The hosted deployment (`https://raapid-api.vercel.app`) runs with `ALLOW_FAULT_INJECTION=false`
and `ALLOW_LLM_CONFIG_UPDATES=false` (no auth, so these stay off in public). The tour's "Break the
AI" beats and the real-model-key beat only do something on a server where those are enabled — i.e.
your own machine. The tour still runs against the hosted site; it just skips the disabled buttons
quietly (console warnings only, nothing breaks).

**Recommended: run the app locally before recording.**

```bash
scripts/run_mvp.sh
```

or just the API:

```bash
ALLOW_FAULT_INJECTION=true ALLOW_LLM_CONFIG_UPDATES=true \
  python -m uvicorn app.api:create_app --factory --port 8000
```

then open `http://localhost:8000/app`.

## Install (unpacked)

1. `chrome://extensions` → enable **Developer mode** (top right).
2. **Load unpacked** → select this `extension/` folder.
3. Pin the extension (puzzle-piece icon in the toolbar → pin "RAAPID Demo Recorder").

## Record

1. Open the RAAPID app tab (`http://localhost:8000/app` or the hosted URL) and make sure it's the
   **active, focused tab** — tab capture records whatever tab is active when you click Start.
2. Click the extension icon. Leave "Start the scripted tour automatically" checked.
3. Click **Start**. Chrome will ask for tab-capture permission once; allow it.
4. The tour runs on its own: a caption bar at the bottom of the page names each beat and the line
   being narrated, so you can read along live, or just let it run silently and record a voiceover
   afterward to the timed script in `docs/VOICEOVER_SCRIPT.md`.
5. Two beats pause and wait rather than act, because a browser will not let any extension drive
   them: **dragging a file onto the upload dropzone**, and **pasting a real API key into Model
   Settings**. Do each by hand when the caption says so, then let it continue (both are timed
   pauses — a few seconds — not a hard stop).
6. When the tour finishes (or whenever you want to stop early), click **Stop** in the popup. A
   save dialog opens for `raapid-demo-<timestamp>.webm`.

## After recording

The file is WebM (VP9 + Opus). To get an MP4, or to mux in a separate voiceover track once you
have one:

```bash
ffmpeg -i raapid-demo-2026-11-30.webm -c:v libx264 -crf 18 -preset slow -c:a aac raapid-demo.mp4

# once you have a final narration track (see docs/VOICEOVER_SCRIPT.md):
ffmpeg -i raapid-demo.mp4 -i voiceover-final.wav -map 0:v -map 1:a -c:v copy -shortest raapid-demo-final.mp4
```

## Editing the tour

`tour-steps.js` is a flat, readable list of "beats" — one per demo moment — each with the
narration line (`say`, also used to pace how long the beat holds before moving on) and the actions
to perform (`goto` a view, `fill` a field, `click` a button, `waitFor` a result, `highlight` an
element, `scrollTo`). It references real selectors from `app/web/index.html`; if the UI changes,
update this file to match. `content.js` is the generic runner — it shouldn't need to change unless
you add a new action type.

Every `click`/`waitFor` can be marked `optional: true`, which makes the runner log a console
warning and move on instead of stalling — used for the fault-injection buttons, which are disabled
on servers where `ALLOW_FAULT_INJECTION` is off.

## Permissions, honestly

- `tabCapture` — records the tab's video (and its audio, though the app has none).
- `downloads` — saves the `.webm` when you click Stop.
- `scripting` / `activeTab` / `offscreen` — required by Chrome's MV3 tab-recording pattern (the
  actual `MediaRecorder` has to run in an offscreen document; service workers have no DOM).
- `host_permissions` is scoped to `localhost`, `127.0.0.1` and `*.vercel.app` — the extension's
  content script only runs on those origins, nothing else.

Nothing here reads page content beyond the RAAPID app itself, and nothing leaves the browser except
the final download to your own disk.

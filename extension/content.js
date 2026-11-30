// RAAPID Demo Recorder — tour runner. Injected after tour-steps.js, so RAAPID_TOUR is in scope.
(() => {
  if (window.__raapidTourInstalled) return;
  window.__raapidTourInstalled = true;

  let running = false;
  let stopRequested = false;

  // ---------------------------------------------------------------- on-screen caption + ring overlay
  const style = document.createElement("style");
  style.textContent = `
    #raapid-tour-caption{position:fixed;left:24px;right:24px;bottom:24px;z-index:2147483647;
      background:rgba(10,12,14,.92);color:#f3f5f7;font:500 16px/1.5 -apple-system,"Segoe UI",Inter,sans-serif;
      padding:14px 20px;border-radius:12px;box-shadow:0 16px 40px -16px rgba(0,0,0,.6);
      max-width:860px;margin:0 auto;opacity:0;transform:translateY(8px);
      transition:opacity .35s ease,transform .35s ease;pointer-events:none}
    #raapid-tour-caption.show{opacity:1;transform:translateY(0)}
    #raapid-tour-caption b{color:#5eead4;font:600 11px/1 "JetBrains Mono",monospace;
      text-transform:uppercase;letter-spacing:.07em;display:block;margin-bottom:4px}
    .raapid-tour-ring{outline:3px solid #2dd4bf !important;outline-offset:3px !important;
      border-radius:8px;transition:outline-color .2s ease}
  `;
  document.documentElement.appendChild(style);

  const caption = document.createElement("div");
  caption.id = "raapid-tour-caption";
  document.documentElement.appendChild(caption);

  function showCaption(id, text) {
    caption.innerHTML = `<b>${id.replace(/-/g, " ")}</b>${text}`;
    caption.classList.add("show");
  }
  function hideCaption() { caption.classList.remove("show"); }

  // ---------------------------------------------------------------- dom helpers
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  function qs(sel) { try { return document.querySelector(sel); } catch { return null; } }

  async function waitFor(sel, { timeoutMs = 10000, textIncludes } = {}) {
    const start = Date.now();
    while (Date.now() - start < timeoutMs) {
      const el = qs(sel);
      if (el && (!textIncludes || el.innerText.includes(textIncludes))) return el;
      await sleep(150);
      if (stopRequested) return null;
    }
    return null;
  }

  function ring(el, ms = 1200) {
    if (!el) return;
    el.classList.add("raapid-tour-ring");
    setTimeout(() => el.classList.remove("raapid-tour-ring"), ms);
  }

  async function scrollTo(sel) {
    const el = qs(sel);
    if (!el) return;
    el.scrollIntoView({ behavior: "smooth", block: "center" });
    await sleep(500);
  }

  async function typeInto(el, text) {
    el.focus();
    el.value = "";
    const chunk = 2;
    for (let i = 0; i < text.length; i += chunk) {
      el.value = text.slice(0, i + chunk);
      el.dispatchEvent(new Event("input", { bubbles: true }));
      await sleep(14);
      if (stopRequested) break;
    }
    el.dispatchEvent(new Event("change", { bubbles: true }));
  }

  // ---------------------------------------------------------------- action runner
  async function runAction(a) {
    switch (a.type) {
      case "wait":
        await sleep(a.ms || 500);
        return;
      case "goto": {
        const btn = qs(`nav button[data-view="${a.view}"]`);
        if (btn) { ring(btn, 700); btn.click(); }
        await sleep(500);
        return;
      }
      case "fill": {
        const el = qs(a.sel);
        if (!el) { if (!a.optional) console.warn("[raapid-tour] fill: missing", a.sel); return; }
        ring(el, 900);
        await scrollTo(a.sel);
        await typeInto(el, a.text);
        return;
      }
      case "select": {
        const el = qs(a.sel);
        if (!el) return;
        ring(el, 700);
        el.value = a.value;
        el.dispatchEvent(new Event("change", { bubbles: true }));
        await sleep(400);
        return;
      }
      case "click": {
        const el = qs(a.sel);
        if (!el || el.disabled) {
          if (!a.optional) console.warn("[raapid-tour] click: missing/disabled", a.sel);
          return;
        }
        await scrollTo(a.sel);
        ring(el, 700);
        await sleep(250);
        el.click();
        return;
      }
      case "waitFor": {
        const el = await waitFor(a.sel, a);
        if (!el && !a.optional) console.warn("[raapid-tour] waitFor timed out:", a.sel);
        return;
      }
      case "scrollTo":
        await scrollTo(a.sel);
        return;
      case "highlight": {
        const el = qs(a.sel);
        if (el) { await scrollTo(a.sel); ring(el, a.ms || 1200); await sleep(Math.min(a.ms || 1200, 1200)); }
        return;
      }
      case "manual":
        // Deliberately not automated — file pickers and credential fields can't be driven
        // by a content script. The caption already names the step; just hold here.
        await sleep(400);
        return;
      default:
        console.warn("[raapid-tour] unknown action", a);
    }
  }

  async function runBeat(beat) {
    showCaption(beat.id, beat.say || "");
    for (const action of beat.actions || []) {
      if (stopRequested) return;
      await runAction(action);
    }
  }

  function paceMs(say) {
    const words = (say || "").trim().split(/\s+/).filter(Boolean).length;
    return Math.max(2200, Math.round(words * 430));
  }

  async function runTour() {
    if (running) return;
    running = true;
    stopRequested = false;
    chrome.runtime.sendMessage({ type: "tour-status", status: "running", total: RAAPID_TOUR.length });
    for (let i = 0; i < RAAPID_TOUR.length; i++) {
      if (stopRequested) break;
      const beat = RAAPID_TOUR[i];
      chrome.runtime.sendMessage({ type: "tour-status", status: "beat", index: i, id: beat.id, total: RAAPID_TOUR.length });
      const started = Date.now();
      await runBeat(beat);
      const elapsed = Date.now() - started;
      const target = paceMs(beat.say);
      if (elapsed < target && !stopRequested) await sleep(target - elapsed);
    }
    hideCaption();
    running = false;
    chrome.runtime.sendMessage({ type: "tour-status", status: stopRequested ? "stopped" : "done" });
  }

  chrome.runtime.onMessage.addListener((msg) => {
    if (msg.type === "start-tour") runTour();
    if (msg.type === "stop-tour") { stopRequested = true; hideCaption(); }
  });

  // Exposed so the tour can also be run from the DevTools console without the extension at all
  // (handy for a quick dry run, or if someone just wants the captions without recording), and so
  // it can be driven from an automated test harness.
  window.__raapidRunTour = runTour;
  window.__raapidStopTour = () => { stopRequested = true; hideCaption(); };
})();

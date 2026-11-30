// RAAPID Demo Recorder — service worker. Owns the tabCapture -> offscreen-document -> MediaRecorder
// pipeline (MV3 service workers have no DOM, so recording itself happens in an offscreen document).

const OFFSCREEN_URL = "offscreen.html";

async function hasOffscreenDocument() {
  const contexts = await chrome.runtime.getContexts({ contextTypes: ["OFFSCREEN_DOCUMENT"] });
  return contexts.length > 0;
}

async function ensureOffscreenDocument() {
  if (await hasOffscreenDocument()) return;
  await chrome.offscreen.createDocument({
    url: OFFSCREEN_URL,
    reasons: ["USER_MEDIA"],
    justification: "Record the active tab for a scripted RAAPID demo walkthrough.",
  });
}

let recordingTabId = null;

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  (async () => {
    if (msg.type === "start-recording") {
      const tabId = msg.tabId;
      recordingTabId = tabId;
      const streamId = await chrome.tabCapture.getMediaStreamId({ targetTabId: tabId });
      await ensureOffscreenDocument();
      chrome.runtime.sendMessage({ type: "offscreen-start", streamId });
      sendResponse({ ok: true });
      return;
    }
    if (msg.type === "stop-recording") {
      chrome.runtime.sendMessage({ type: "offscreen-stop" });
      sendResponse({ ok: true });
      return;
    }
    if (msg.type === "start-tour-relay" && recordingTabId != null) {
      chrome.tabs.sendMessage(recordingTabId, { type: "start-tour" });
      sendResponse({ ok: true });
      return;
    }
    if (msg.type === "stop-tour-relay" && recordingTabId != null) {
      chrome.tabs.sendMessage(recordingTabId, { type: "stop-tour" });
      sendResponse({ ok: true });
      return;
    }
    // Relay tour progress and recording-complete events from offscreen/content up to the popup,
    // which may not be open — chrome.runtime.sendMessage without a popup listening is a silent no-op.
    sendResponse({ ok: true });
  })();
  return true; // keep the message channel open for the async sendResponse above
});

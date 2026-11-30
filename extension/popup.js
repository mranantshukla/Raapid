const startBtn = document.getElementById("start-btn");
const stopBtn = document.getElementById("stop-btn");
const autoTour = document.getElementById("auto-tour");
const statusEl = document.getElementById("status");

function setStatus(html) { statusEl.innerHTML = html; }

let activeTabId = null;

startBtn.onclick = async () => {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!tab) { setStatus("No active tab found."); return; }
  activeTabId = tab.id;
  startBtn.disabled = true;
  setStatus("Starting capture…");
  try {
    await chrome.runtime.sendMessage({ type: "start-recording", tabId: tab.id });
    setStatus("<b>Recording.</b>" + (autoTour.checked ? " Starting tour…" : " Tour not started — drive the app yourself."));
    stopBtn.disabled = false;
    if (autoTour.checked) {
      await chrome.tabs.sendMessage(tab.id, { type: "start-tour" }).catch(() => {
        setStatus("<b>Recording.</b> Could not reach the page script — reload the RAAPID tab and try again.");
      });
    }
  } catch (e) {
    setStatus("Failed to start: " + e.message);
    startBtn.disabled = false;
  }
};

stopBtn.onclick = async () => {
  stopBtn.disabled = true;
  if (activeTabId != null) {
    await chrome.tabs.sendMessage(activeTabId, { type: "stop-tour" }).catch(() => {});
  }
  await chrome.runtime.sendMessage({ type: "stop-recording" });
  setStatus("Finishing up… a save dialog will appear for the .webm file.");
  startBtn.disabled = false;
};

chrome.runtime.onMessage.addListener((msg) => {
  if (msg.type === "tour-status") {
    if (msg.status === "running") setStatus(`<b>Recording.</b> Tour started (${msg.total} beats).`);
    if (msg.status === "beat") setStatus(`<b>Recording.</b> Beat ${msg.index + 1}/${msg.total}: ${msg.id.replace(/-/g, " ")}`);
    if (msg.status === "done") setStatus("<b>Tour finished.</b> Click Stop to save the recording.");
    if (msg.status === "stopped") setStatus("Tour stopped.");
  }
  if (msg.type === "recording-complete") {
    setStatus("<b>Saved.</b> Check your downloads for raapid-demo-*.webm.");
    stopBtn.disabled = true;
  }
});

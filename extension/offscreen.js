// RAAPID Demo Recorder — offscreen document. Runs MediaRecorder against the tab stream handed to us
// by the service worker (service workers have no MediaRecorder / getUserMedia of their own).

let recorder = null;
let chunks = [];
let mediaStream = null;

async function startRecording(streamId) {
  mediaStream = await navigator.mediaDevices.getUserMedia({
    audio: {
      mandatory: { chromeMediaSource: "tab", chromeMediaSourceId: streamId },
    },
    video: {
      mandatory: { chromeMediaSource: "tab", chromeMediaSourceId: streamId, maxWidth: 1920, maxHeight: 1080 },
    },
  });

  // Keep the tab's own audio audible while we capture it (optional, app has no audio, harmless either way).
  try {
    const ctx = new AudioContext();
    const src = ctx.createMediaStreamSource(mediaStream);
    src.connect(ctx.destination);
  } catch { /* non-fatal */ }

  chunks = [];
  const mimeType = MediaRecorder.isTypeSupported("video/webm;codecs=vp9,opus")
    ? "video/webm;codecs=vp9,opus"
    : "video/webm";
  recorder = new MediaRecorder(mediaStream, { mimeType, videoBitsPerSecond: 6_000_000 });
  recorder.ondataavailable = (e) => { if (e.data && e.data.size > 0) chunks.push(e.data); };
  recorder.onstop = async () => {
    const blob = new Blob(chunks, { type: "video/webm" });
    const url = URL.createObjectURL(blob);
    const stamp = new Date().toISOString().replace(/[:.]/g, "-");
    // Offscreen documents run in the extension's own process, so chrome.downloads is available here
    // directly — no need to round-trip a (potentially huge) data URL through runtime messaging.
    chrome.downloads.download(
      { url, filename: `raapid-demo-${stamp}.webm`, saveAs: true },
      () => { setTimeout(() => URL.revokeObjectURL(url), 30000); }
    );
    chrome.runtime.sendMessage({ type: "recording-complete" });
    mediaStream.getTracks().forEach((t) => t.stop());
    mediaStream = null;
  };
  recorder.start(1000);
}

function stopRecording() {
  if (recorder && recorder.state !== "inactive") recorder.stop();
}

chrome.runtime.onMessage.addListener((msg) => {
  if (msg.type === "offscreen-start") startRecording(msg.streamId);
  if (msg.type === "offscreen-stop") stopRecording();
});

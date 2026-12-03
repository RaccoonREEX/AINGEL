/*
 * Offscreen document: records the tab's audio in ~5 s pieces, keeps it audible, skips silent pieces and sends the
 * rest to the AINGEL server for transcription. Each transcript goes back to the tab through the service worker.
 */
let stream: MediaStream | null = null;
let ctx: AudioContext | null = null;
let analyser: AnalyserNode | null = null;
let running = false;
let recorder: MediaRecorder | null = null;
let job = { tabId: 0, server: "", token: "" };
let previous = "";
const SEGMENT_MS = 5000;

function loudness(): number {
  if (!analyser) return 0;
  const data = new Float32Array(analyser.fftSize);
  analyser.getFloatTimeDomainData(data);
  let sum = 0;
  for (const v of data) sum += v * v;
  return Math.sqrt(sum / data.length);
}

async function send(blob: Blob) {
  const form = new FormData();
  form.append("audio", blob, "tab.webm");
  form.append("previous", previous);
  try {
    const response = await fetch(job.server.replace(/\/+$/, "") + "/api/v1/ext/transcribe/", {
      method: "POST", headers: { Authorization: "Bearer " + job.token }, body: form,
    });
    const body = await response.json().catch(() => ({}));
    if (!response.ok) { chrome.runtime.sendMessage({ type: "status", tabId: job.tabId, text: "error:" + (body.error || response.status) }); return; }
    const text = (body.text || "").trim();
    if (text) {
      previous = (previous + " " + text).slice(-300);
      chrome.runtime.sendMessage({ type: "heard", tabId: job.tabId, text });
    }
  } catch {
    chrome.runtime.sendMessage({ type: "status", tabId: job.tabId, text: "error:network" });
  }
}

function segment() {
  if (!running || !stream) return;
  const chunks: Blob[] = [];
  let peak = 0;
  const meter = window.setInterval(() => { peak = Math.max(peak, loudness()); }, 120);
  const rec = new MediaRecorder(stream, { mimeType: "audio/webm;codecs=opus" });
  recorder = rec;
  rec.ondataavailable = (e) => { if (e.data.size) chunks.push(e.data); };
  rec.onstop = () => {
    clearInterval(meter);
    if (running) segment();
    if (peak > 0.012 && chunks.length) void send(new Blob(chunks, { type: "audio/webm" }));
  };
  rec.start();
  window.setTimeout(() => { if (rec.state === "recording") rec.stop(); }, SEGMENT_MS);
}

async function start(streamId: string) {
  stop();
  stream = await navigator.mediaDevices.getUserMedia({
    audio: { mandatory: { chromeMediaSource: "tab", chromeMediaSourceId: streamId } } as unknown as MediaTrackConstraints,
    video: false,
  });
  ctx = new AudioContext();
  const source = ctx.createMediaStreamSource(stream);
  analyser = ctx.createAnalyser();
  analyser.fftSize = 2048;
  source.connect(analyser);
  source.connect(ctx.destination); // capturing a tab mutes it: play it back
  running = true;
  previous = "";
  segment();
}

function stop() {
  running = false;
  if (recorder?.state === "recording") recorder.stop();
  recorder = null;
  stream?.getTracks().forEach((t) => t.stop());
  stream = null;
  void ctx?.close().catch(() => {});
  ctx = null; analyser = null;
}

chrome.runtime.onMessage.addListener((msg) => {
  if (msg?.target !== "offscreen") return false;
  if (msg.type === "start") {
    job = { tabId: msg.tabId, server: msg.server, token: msg.token };
    start(msg.streamId).catch(() => chrome.runtime.sendMessage({ type: "status", tabId: msg.tabId, text: "error:capture" }));
  }
  if (msg.type === "stop") stop();
  return false;
});

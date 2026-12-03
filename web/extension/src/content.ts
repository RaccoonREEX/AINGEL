/*
 * AINGEL over any page: a floating, draggable window with the orb and the 3D hands that signs what the page says.
 * Text sources: YouTube captions (turned on automatically), any <video> subtitle track, or the tab's audio
 * transcribed by the server (started from the toolbar popup).
 */
import { OrbRenderer } from "../../src/components/aingel/orb-core";
import type { OrbOptions, OrbState } from "../../src/components/aingel/orb.types";
import { createHands, webglAvailable, type Hands3D } from "../../src/components/aingel/hands3d";
import { HANDS_SPEED } from "../../src/components/aingel/signData";
import { GLOSS_VOCABULARY, buildSentence, glossSeq, signName, type SignId } from "../../src/components/aingel/signLexicon";
import { loadSettings, saveSettings, type Settings } from "./shared";

type Api = { show: () => void; hide: () => void; toggle: () => void };
const w = window as unknown as { __aingelExt?: Api };

const CSS = `
:host { all: initial; }
.panel { position: fixed; z-index: 2147483647; display: flex; flex-direction: column; align-items: center;
  background: rgba(255,255,255,.92); backdrop-filter: blur(8px); border: 1px solid rgba(9,46,102,.18);
  border-radius: 20px; box-shadow: 0 12px 40px rgba(9,46,102,.25); font: 13px/1.35 system-ui, -apple-system, Segoe UI, sans-serif;
  color: #092E66; user-select: none; overflow: hidden; }
.panel.min .stage, .panel.min .cap, .panel.min .chips { display: none; }
.bar { width: 100%; box-sizing: border-box; display: flex; align-items: center; gap: 6px; padding: 6px 8px 4px 12px; cursor: grab; }
.bar:active { cursor: grabbing; }
.bar b { flex: 1; font-size: 12px; letter-spacing: .08em; }
.dot { width: 8px; height: 8px; border-radius: 50%; background: #c9d3e3; }
.dot.on { background: #EBA934; box-shadow: 0 0 0 3px rgba(235,169,52,.25); }
button { all: unset; cursor: pointer; width: 24px; height: 24px; border-radius: 50%; display: grid; place-items: center;
  font-size: 14px; color: #092E66; }
button:hover { background: rgba(9,46,102,.08); }
.stage { position: relative; }
.orb { position: absolute; }
.hands { position: absolute; inset: 0; pointer-events: none; }
.cap { width: 100%; box-sizing: border-box; padding: 4px 12px 2px; min-height: 20px; text-align: center; font-size: 13px; color: #1b2b45; }
.chips { display: flex; flex-wrap: wrap; justify-content: center; gap: 4px; padding: 2px 10px 10px; max-width: 100%; }
.chip { font-size: 11px; padding: 2px 7px; border-radius: 999px; background: #eef3fb; color: #092E66; }
.chip.on { background: #092E66; color: #fff; }
`;

let settings: Settings;
let root: ShadowRoot, panel: HTMLDivElement, stage: HTMLDivElement, capEl: HTMLDivElement, chipsEl: HTMLDivElement, dot: HTMLSpanElement;
let orb: OrbRenderer | null = null;
let hands: Hands3D | null = null;
let shown = false;
let orbState: OrbState = "idle";
let seq: SignId[] = [];
const queue: { seq: SignId[]; text: string }[] = [];
let playing = false;
let pausedByUs: HTMLVideoElement | null = null;
const es = () => settings.locale.startsWith("es");

function geometry() {
  const r = [28, 36, 46][settings.size] ?? 36;
  const W = Math.round(r * 6.2), H = Math.round(r * 5.3), cy = r * 2, S = Math.round(r / 0.29);
  return { r, W, H, cy, S };
}

function orbOptions(): OrbOptions {
  const { S } = geometry();
  return { state: orbState, size: S, configured: true, face: true, eyes: true, arcs: false, tone: "light", density: 0, reducedMotion: false };
}

function setOrb(state: OrbState) { orbState = state; orb?.update(orbOptions()); }

function layout() {
  const { r, W, H, cy, S } = geometry();
  stage.style.width = W + "px"; stage.style.height = H + "px";
  panel.style.width = W + "px";
  const orbBox = stage.querySelector<HTMLDivElement>(".orb")!;
  orbBox.style.left = (W - S) / 2 + "px"; orbBox.style.top = cy - S / 2 + "px";
  orb?.update(orbOptions());
  hands?.layout(W, H, W / 2, cy, r);
}

function build() {
  const host = document.createElement("div");
  host.id = "aingel-extension";
  document.documentElement.appendChild(host);
  root = host.attachShadow({ mode: "open" });
  root.innerHTML = `<style>${CSS}</style>
    <div class="panel" role="complementary" aria-label="AINGEL">
      <div class="bar"><span class="dot"></span><b>AINGEL</b>
        <button class="size" title="${es() ? "Tamaño" : "Size"}">⤢</button>
        <button class="min" title="${es() ? "Minimizar" : "Minimise"}">–</button>
        <button class="close" title="${es() ? "Cerrar" : "Close"}">×</button></div>
      <div class="stage"><div class="orb"><canvas></canvas></div><div class="hands"></div></div>
      <div class="cap" aria-live="polite"></div>
      <div class="chips"></div>
    </div>`;
  panel = root.querySelector(".panel")!;
  stage = root.querySelector(".stage")!;
  capEl = root.querySelector(".cap")!;
  chipsEl = root.querySelector(".chips")!;
  dot = root.querySelector(".dot")!;
  const saved = JSON.parse(sessionStorage.getItem("aingel-ext-pos") || "null");
  panel.style.right = saved ? "" : "24px"; panel.style.bottom = saved ? "" : "90px";
  if (saved) { panel.style.left = saved.x + "px"; panel.style.top = saved.y + "px"; }

  orb = new OrbRenderer(root.querySelector("canvas")!, orbOptions());
  orb.start();
  if (webglAvailable()) {
    try { hands = createHands(root.querySelector<HTMLDivElement>(".hands")!, onSign); hands.setSpeed(HANDS_SPEED); } catch { hands = null; }
  }
  layout();

  // Drag by the bar; the position is kept for this tab.
  const bar = root.querySelector<HTMLDivElement>(".bar")!;
  bar.addEventListener("pointerdown", (e) => {
    if ((e.target as HTMLElement).closest("button")) return;
    const rect = panel.getBoundingClientRect(), dx = e.clientX - rect.left, dy = e.clientY - rect.top;
    bar.setPointerCapture(e.pointerId);
    const move = (ev: PointerEvent) => {
      const x = Math.max(0, Math.min(innerWidth - rect.width, ev.clientX - dx)), y = Math.max(0, Math.min(innerHeight - 40, ev.clientY - dy));
      Object.assign(panel.style, { left: x + "px", top: y + "px", right: "", bottom: "" });
    };
    const up = () => {
      bar.removeEventListener("pointermove", move); bar.removeEventListener("pointerup", up);
      const r = panel.getBoundingClientRect();
      sessionStorage.setItem("aingel-ext-pos", JSON.stringify({ x: r.left, y: r.top }));
    };
    bar.addEventListener("pointermove", move); bar.addEventListener("pointerup", up);
  });
  root.querySelector(".close")!.addEventListener("click", () => hide());
  root.querySelector(".min")!.addEventListener("click", () => panel.classList.toggle("min"));
  root.querySelector(".size")!.addEventListener("click", () => { settings.size = (settings.size + 1) % 3; void saveSettings({ size: settings.size }); layout(); });
}

function show() {
  if (!panel) build();
  panel.style.display = "";
  shown = true;
}
function hide() {
  if (panel) panel.style.display = "none";
  shown = false;
  queue.length = 0;
  resumeVideo();
}

function onSign(i: number) {
  chipsEl.querySelectorAll(".chip").forEach((c, j) => c.classList.toggle("on", j === i));
  if (i < 0) { playing = false; setOrb("idle"); playNext(); }
}

function renderChips(ids: SignId[]) {
  chipsEl.innerHTML = "";
  for (const id of ids.slice(0, 24)) {
    const c = document.createElement("span"); c.className = "chip"; c.textContent = signName(id, es()); chipsEl.appendChild(c);
  }
}

function playNext() {
  const next = queue.shift();
  if (!next) { resumeVideo(); return; }
  playing = true;
  seq = next.seq;
  capEl.textContent = next.text;
  renderChips(seq);
  setOrb("speaking");
  if (hands) hands.play(seq);
  else window.setTimeout(() => onSign(-1), 600 * seq.length);
  if (settings.pauseWhenBehind && queue.length >= 2) pauseVideo();
}

function currentVideo(): HTMLVideoElement | null {
  return document.querySelector("video");
}
function pauseVideo() {
  const v = currentVideo();
  if (v && !v.paused) { v.pause(); pausedByUs = v; }
}
function resumeVideo() {
  if (pausedByUs && queue.length === 0) { void pausedByUs.play().catch(() => {}); pausedByUs = null; }
}

/** One sentence heard or read on the page → signs (by meaning on the server, the local rule otherwise). */
async function say(text: string) {
  const clean = text.replace(/\s+/g, " ").trim();
  if (!clean || !shown) return;
  if (!playing) { capEl.textContent = clean; setOrb("thinking"); }
  let signs: SignId[] | null = null;
  try {
    const r = await chrome.runtime.sendMessage({ type: "gloss", text: clean.slice(0, 300), vocabulary: GLOSS_VOCABULARY });
    if (r?.ok) signs = glossSeq(r.gloss);
  } catch { /* offline: local rule */ }
  if (!signs?.length) signs = buildSentence(clean)?.seq ?? null;
  if (!signs?.length) { if (!playing) setOrb("idle"); return; }
  queue.push({ seq: signs, text: clean });
  if (queue.length > 4) queue.splice(0, queue.length - 4);
  if (!playing) playNext();
  else if (settings.pauseWhenBehind && queue.length >= 2) pauseVideo();
}

/* ---------- Sources ---------- */

/** YouTube: read the rendered captions and turn them on if they are off. */
function youtubeCaptions() {
  let committed: string[] = [], pending: string[] = [];
  let timer = 0, lastHref = "", clickedFor = "";
  const norm = (s: string) => s.toLowerCase().replace(/[^\p{L}\p{N}]/gu, "");
  const flush = () => {
    clearTimeout(timer);
    if (!pending.length) return;
    const text = pending.join(" ");
    committed = committed.concat(pending).slice(-60);
    pending = [];
    void say(text);
  };
  const read = () => {
    const words = Array.from(document.querySelectorAll(".ytp-caption-segment")).map((e) => e.textContent || "").join(" ").split(/\s+/).filter(Boolean);
    if (!words.length) return;
    const tail = committed.concat(pending).slice(-40).map(norm);
    const visible = words.map(norm);
    let k = 0;
    for (let n = Math.min(visible.length, tail.length); n > 0; n--) {
      if (tail.slice(-n).join(" ") === visible.slice(0, n).join(" ")) { k = n; break; }
    }
    // Rolling captions rewrite their last word: skip words already contained at the end of what we have.
    if (!k && visible.every((x) => tail.includes(x))) return;
    const fresh = words.slice(k);
    if (!fresh.length) return;
    pending.push(...fresh);
    clearTimeout(timer);
    if (pending.length >= 12 || /[.?!¿¡]$/.test(fresh[fresh.length - 1])) flush();
    else timer = window.setTimeout(flush, 1400);
  };
  let scheduled = false;
  new MutationObserver(() => {
    if (scheduled || !shown) return;
    scheduled = true;
    requestAnimationFrame(() => { scheduled = false; read(); });
  }).observe(document.documentElement, { childList: true, subtree: true, characterData: true });

  // Watch pages show AINGEL; captions are switched on once per video.
  window.setInterval(() => {
    const watching = location.pathname.startsWith("/watch") || location.pathname.startsWith("/shorts");
    if (location.href !== lastHref) { lastHref = location.href; committed = []; pending = []; queue.length = 0; }
    if (!settings.youtube) return;
    if (watching && !shown) show();
    if (!watching && shown) hide();
    const button = document.querySelector<HTMLButtonElement>(".ytp-subtitles-button");
    if (watching && button && button.getAttribute("aria-pressed") === "false" && clickedFor !== location.href && button.offsetParent) {
      clickedFor = location.href;
      button.click();
    }
  }, 1000);
}

/** Any other page: subtitle tracks of <video> elements. */
function videoTracks() {
  const seen = new WeakSet<TextTrack>();
  const attach = () => {
    document.querySelectorAll("video").forEach((v) => {
      for (const track of Array.from(v.textTracks)) {
        if (seen.has(track) || (track.kind !== "subtitles" && track.kind !== "captions")) continue;
        seen.add(track);
        if (track.mode === "disabled") track.mode = "hidden";
        track.addEventListener("cuechange", () => {
          const cues = Array.from(track.activeCues || []) as VTTCue[];
          const text = cues.map((c) => c.text.replace(/<[^>]+>/g, "")).join(" ");
          if (text) void say(text);
        });
      }
    });
  };
  attach();
  window.setInterval(attach, 3000);
}

/* ---------- Start ---------- */

async function init() {
  settings = await loadSettings();
  chrome.storage.onChanged.addListener(async () => { settings = await loadSettings(); });
  chrome.runtime.onMessage.addListener((msg) => {
    if (msg?.type === "show") show();
    if (msg?.type === "hide") hide();
    if (msg?.type === "heard") { if (!shown) show(); void say(msg.text); }
    if (msg?.type === "status") {
      dot?.classList.toggle("on", msg.text === "listening");
      if (typeof msg.text === "string" && msg.text.startsWith("error:") && capEl) capEl.textContent = es() ? "No pude escuchar la pestaña." : "I couldn't listen to the tab.";
    }
    return false;
  });
  const youtube = /(^|\.)youtube\.com$/.test(location.hostname);
  if (youtube) youtubeCaptions();
  else { show(); videoTracks(); }
}

if (w.__aingelExt) w.__aingelExt.show();
else {
  w.__aingelExt = { show, hide, toggle: () => (shown ? hide() : show()) };
  void init();
}

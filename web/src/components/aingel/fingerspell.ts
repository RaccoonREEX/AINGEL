/*
 * Fingerspelling reader: MediaPipe Hand Landmarker (21 points per hand, in the browser) compared with the hand
 * shapes of AINGEL's own alphabet (signData.ts). Static letters only: j, z and ñ move, and r has the same
 * catalogue shape as u, so those are not read.
 * Models load on demand from jsDelivr / Google's model bucket the first time the reader starts.
 */
import { HS, handGeo, hsVec } from "./signData";

type Pt = { x: number; y: number; z: number };
type Orientation = "up" | "side" | "down";

const WASM = "https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.21/wasm";
const MODEL = "https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task";

/** Letters read from a still hand, their hand shape and how the hand points. */
const LETTERS: [string, string, Orientation][] = [
  ["a", "a", "up"], ["b", "b", "up"], ["c", "c", "up"], ["d", "d", "up"], ["e", "e", "up"], ["f", "f", "up"],
  ["g", "g", "side"], ["h", "h", "side"], ["i", "i", "up"], ["k", "k", "up"], ["l", "l", "up"], ["m", "m", "up"],
  ["n", "n", "up"], ["o", "o", "up"], ["p", "k", "down"], ["q", "g", "down"], ["s", "s", "up"],
  ["t", "t", "up"], ["u", "u", "up"], ["v", "v", "up"], ["w", "w", "up"], ["x", "x", "up"], ["y", "y", "up"],
];

const d = (a: Pt, b: Pt) => Math.hypot(a.x - b.x, a.y - b.y, a.z - b.z);
const sub = (a: Pt, b: Pt) => ({ x: a.x - b.x, y: a.y - b.y, z: a.z - b.z });
const angle = (u: Pt, v: Pt) => {
  const c = (u.x * v.x + u.y * v.y + u.z * v.z) / (Math.hypot(u.x, u.y, u.z) * Math.hypot(v.x, v.y, v.z) || 1);
  return Math.acos(Math.max(-1, Math.min(1, c))) / Math.PI;
};

/** Scale- and rotation-free description of a hand: how straight each finger is, where the thumb is, spreads. */
export function features(p: Pt[]): number[] {
  const palm = d(p[0], p[9]) || 1;
  const out: number[] = [];
  for (const f of [5, 9, 13, 17]) {
    const bones = d(p[f], p[f + 1]) + d(p[f + 1], p[f + 2]) + d(p[f + 2], p[f + 3]);
    out.push(d(p[f], p[f + 3]) / (bones || 1));          // 1 straight, ~0.3 folded
    out.push(d(p[0], p[f + 3]) / palm);                   // fingertip far from the wrist?
  }
  const thumbBones = d(p[2], p[3]) + d(p[3], p[4]);
  out.push(d(p[2], p[4]) / (thumbBones || 1));
  out.push(d(p[4], p[5]) / palm, d(p[4], p[17]) / palm, d(p[4], p[8]) / palm, d(p[4], p[12]) / palm, d(p[4], p[9]) / palm);
  out.push(angle(sub(p[8], p[5]), sub(p[12], p[9])), angle(sub(p[12], p[9]), sub(p[16], p[13])));
  out.push(d(p[8], p[12]) / (d(p[5], p[9]) || 1));     // index/middle tips together (r), parallel (u) or apart (v)
  return out;
}
const WEIGHTS = [3, 1.2, 3, 1.2, 3, 1.2, 3, 1.2, 1.5, 1.5, 1, 1.5, 1.2, 1, 5, 1.5, 3];

function orientation(p: Pt[]): Orientation {
  const v = sub(p[9], p[0]); // wrist → middle knuckle, image y down
  if (v.y > Math.abs(v.x) * 0.8) return "down";
  return Math.abs(v.x) > Math.abs(v.y) * 1.1 ? "side" : "up";
}

/** The catalogue's letter shapes as 21 MediaPipe-style points (same layout as hands3d/convert.ts). */
const TEMPLATES = LETTERS.filter(([, hs]) => HS[hs]).map(([letter, hs, o]) => {
  const g = handGeo(hsVec(hs));
  const pts: Pt[] = new Array(21);
  pts[0] = { x: 0.12, y: 0.5, z: 0 };
  g[4].pts.forEach((q, i) => { pts[1 + i] = { x: q[0], y: q[1], z: q[2] }; });
  for (let f = 0; f < 4; f++) g[f].pts.forEach((q, i) => { pts[5 + f * 4 + i] = { x: q[0], y: q[1], z: q[2] }; });
  return { letter, orientation: o, f: features(pts) };
});

export function classify(points: Pt[]): { letter: string; distance: number } | null {
  const f = features(points), o = orientation(points);
  let best: { letter: string; distance: number } | null = null;
  for (const t of TEMPLATES) {
    let sum = 0;
    for (let i = 0; i < f.length; i++) sum += WEIGHTS[i] * (f[i] - t.f[i]) ** 2;
    const distance = Math.sqrt(sum) + (t.orientation === o ? 0 : 0.6);
    if (!best || distance < best.distance) best = { letter: t.letter, distance };
  }
  return best;
}

type Landmarker = { detectForVideo: (v: HTMLVideoElement, t: number) => { landmarks: Pt[][] }; close: () => void };
let loading: Promise<Landmarker> | null = null;

export function loadLandmarker(): Promise<Landmarker> {
  loading ??= (async () => {
    const { FilesetResolver, HandLandmarker } = await import("@mediapipe/tasks-vision");
    const files = await FilesetResolver.forVisionTasks(WASM);
    return (await HandLandmarker.createFromOptions(files, {
      baseOptions: { modelAssetPath: MODEL, delegate: "GPU" },
      runningMode: "VIDEO",
      numHands: 1,
    })) as unknown as Landmarker;
  })().catch((e) => { loading = null; throw e; });
  return loading;
}

/**
 * Reads letters from a <video>: a letter counts when the hand holds it for ~0.4 s; the same letter twice needs the
 * hand to change or drop first. A pause without a hand (1.2 s) ends the word.
 */
export function startReader(video: HTMLVideoElement, on: { letter: (l: string) => void; space: () => void; live: (l: string | null, hand: boolean) => void }) {
  let stop = false, raf = 0;
  const recent: (string | null)[] = [];
  let last = "", lastAt = 0, handGoneAt = 0, wordOpen = false;
  void loadLandmarker().then((lm) => {
    const step = () => {
      if (stop) return;
      if (video.readyState >= 2 && video.videoWidth) {
        const now = performance.now();
        const result = lm.detectForVideo(video, now);
        const hand = result.landmarks?.[0];
        if (!hand) {
          on.live(null, false);
          recent.length = 0;
          if (!handGoneAt) handGoneAt = now;
          if (wordOpen && now - handGoneAt > 1200) { wordOpen = false; last = ""; on.space(); }
        } else {
          handGoneAt = 0;
          const guess = classify(hand);
          const letter = guess && guess.distance < 1.15 ? guess.letter : null;
          on.live(letter, true);
          recent.push(letter);
          if (recent.length > 10) recent.shift();
          const votes = recent.filter((x) => x === letter).length;
          if (letter && votes >= 7 && (letter !== last || now - lastAt > 1500)) {
            last = letter; lastAt = now; wordOpen = true; recent.length = 0;
            on.letter(letter);
          }
          if (!letter) last = last && now - lastAt > 600 ? "" : last;
        }
      }
      raf = requestAnimationFrame(step);
    };
    step();
  }).catch(() => on.live(null, false));
  return () => { stop = true; cancelAnimationFrame(raf); };
}

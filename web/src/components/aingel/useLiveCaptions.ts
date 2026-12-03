import { useCallback, useEffect, useRef, useState } from "react";
import { useMicrophoneLevel } from "./useMicrophoneLevel";
import { recordingType, transcribe } from "../../api";

type Result = ArrayLike<{ transcript: string }> & { isFinal: boolean };
type Recognition = {
  lang: string; interimResults: boolean; continuous: boolean;
  onresult: ((e: { resultIndex: number; results: ArrayLike<Result> }) => void) | null;
  onend: (() => void) | null; onerror: ((e: { error: string }) => void) | null;
  start: () => void; stop: () => void; abort: () => void;
};
const Recognizer: (new () => Recognition) | undefined =
  typeof window !== "undefined" ? ((window as any).SpeechRecognition || (window as any).webkitSpeechRecognition) : undefined;

export type Caption = { id: number; text: string; final: boolean };

/**
 * Live captions with the browser's continuous speech recognition (Chrome, Edge, Safari). Restarts itself when the
 * recogniser stops after silence, until stop(). Without a recogniser (Firefox), or when it keeps failing, the
 * microphone is recorded in ~5 s pieces that Gemini transcribes on the server. onFinal gets each finished sentence.
 */
export function useLiveCaptions(lang: string, onFinal?: (text: string) => void, profileId?: string) {
  const { start: micStart, stop: micStop, level, getStream } = useMicrophoneLevel();
  const recorder = useRef<MediaRecorder | null>(null);
  const previous = useRef("");
  const failures = useRef(0);
  const [captions, setCaptions] = useState<Caption[]>([]);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<"" | "unsupported" | "denied" | "failed">("");
  const rec = useRef<Recognition | null>(null);
  const wanted = useRef(false);
  const nextId = useRef(1);
  const finalCb = useRef(onFinal); finalCb.current = onFinal;

  const stop = useCallback(() => {
    wanted.current = false;
    rec.current?.stop();
    rec.current = null;
    if (recorder.current?.state === "recording") recorder.current.stop();
    recorder.current = null;
    micStop();
    setRunning(false);
  }, [micStop]);

  const record = useCallback(() => {
    const stream = getStream();
    const type = recordingType();
    if (!wanted.current || !stream || !type || !profileId) return false;
    const pieces: Blob[] = [];
    let peak = 0;
    const meter = window.setInterval(() => { peak = Math.max(peak, level()); }, 120);
    const r = new MediaRecorder(stream, { mimeType: type });
    recorder.current = r;
    r.ondataavailable = (e) => { if (e.data.size) pieces.push(e.data); };
    r.onstop = () => {
      clearInterval(meter);
      if (wanted.current) record();
      if (peak < 0.12 || !pieces.length) return;
      const id = nextId.current++;
      setCaptions((old) => [...old, { id, text: "…", final: false }].slice(-40));
      void transcribe(profileId, new Blob(pieces, { type: r.mimeType || type }), previous.current).then((text) => {
        setCaptions((old) => text ? old.map((c) => (c.id === id ? { id, text, final: true } : c)) : old.filter((c) => c.id !== id));
        if (text) { previous.current = (previous.current + " " + text).slice(-300); finalCb.current?.(text); }
      });
    };
    r.start();
    window.setTimeout(() => { if (r.state === "recording") r.stop(); }, 5000);
    return true;
  }, [getStream, level, profileId]);

  const launch = useCallback(() => {
    if (!Recognizer || !wanted.current) return;
    const r = new Recognizer();
    r.lang = lang; r.interimResults = true; r.continuous = true;
    let pending = nextId.current++;
    r.onresult = (e) => {
      for (let i = e.resultIndex; i < e.results.length; i++) {
        const res = e.results[i];
        const text = res[0].transcript.trim();
        if (!text) continue;
        const id = pending;
        setCaptions((old) => [...old.filter((c) => c.id !== id), { id, text, final: res.isFinal }].slice(-40));
        if (res.isFinal) { pending = nextId.current++; finalCb.current?.(text); }
      }
    };
    r.onerror = (e) => {
      if (e.error === "not-allowed" || e.error === "service-not-allowed") { setError("denied"); stop(); }
      else if (e.error !== "no-speech" && e.error !== "aborted") {
        // Safari / offline: after repeated failures switch to recording + server transcription.
        if (++failures.current >= 2 && profileId) { rec.current = null; r.abort(); record(); return; }
        setError("failed");
      }
    };
    r.onend = () => { if (rec.current === r && wanted.current) window.setTimeout(launch, 150); };
    rec.current = r;
    try { r.start(); } catch { /* already started */ }
  }, [lang, stop, profileId, record]);

  const start = useCallback(async () => {
    setError("");
    failures.current = 0;
    if (!Recognizer && !(profileId && recordingType())) { setError("unsupported"); return false; }
    const mic = await micStart();
    if (!mic) { setError("denied"); return false; }
    wanted.current = true;
    setRunning(true);
    if (Recognizer) launch(); else record();
    return true;
  }, [launch, micStart, profileId, record]);

  const clear = useCallback(() => setCaptions([]), []);
  useEffect(() => () => { wanted.current = false; rec.current?.abort(); micStop(); }, [micStop]);
  return { start, stop, clear, captions, running, error, level, supported: !!Recognizer || !!recordingType() };
}

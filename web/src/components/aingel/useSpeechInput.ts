import { useCallback, useEffect, useRef, useState } from "react";
import { useMicrophoneLevel } from "./useMicrophoneLevel";
import { recordingType, transcribe } from "../../api";

type Recognition = {
  lang: string; interimResults: boolean; continuous: boolean;
  onresult: ((e: { results: ArrayLike<ArrayLike<{ transcript: string }> & { isFinal: boolean }> }) => void) | null;
  onend: (() => void) | null; onerror: ((e: { error: string }) => void) | null;
  start: () => void; stop: () => void; abort: () => void;
};
const Recognizer: (new () => Recognition) | undefined =
  typeof window !== "undefined" ? ((window as any).SpeechRecognition || (window as any).webkitSpeechRecognition) : undefined;

export type SpeechOutcome =
  | { kind: "heard"; text: string }
  | { kind: "nothing" }
  /** Nothing could recognise the speech: the person should continue by typing. */
  | { kind: "unavailable" };

/**
 * Microphone + speech recognition. Uses the browser's recogniser when it has one (Chrome, Edge, Safari) and always
 * records the same audio: when there is no recogniser (Firefox) or it fails (Safari, offline), the recording is
 * transcribed by Gemini on the server. Without a recogniser, listening ends by itself after a pause.
 */
export function useSpeechInput(lang: string, profileId?: string) {
  const { start: micStart, stop: micStop, level, error: micError, getStream } = useMicrophoneLevel();
  const [listening, setListening] = useState(false);
  const [transcript, setTranscript] = useState("");
  const [transcribing, setTranscribing] = useState(false);
  const recognition = useRef<Recognition | null>(null);
  const recorder = useRef<MediaRecorder | null>(null);
  const chunks = useRef<Blob[]>([]);
  const heard = useRef("");
  const failed = useRef(false);
  const done = useRef<((o: SpeechOutcome) => void) | null>(null);
  const generation = useRef(0);
  const silence = useRef(0);

  const stopRecording = useCallback((): Promise<Blob | null> => new Promise((resolve) => {
    const rec = recorder.current;
    recorder.current = null;
    if (!rec || rec.state === "inactive") { resolve(chunks.current.length ? new Blob(chunks.current, { type: chunks.current[0].type }) : null); return; }
    rec.onstop = () => resolve(chunks.current.length ? new Blob(chunks.current, { type: rec.mimeType || chunks.current[0].type }) : null);
    rec.stop();
  }), []);

  const finish = useCallback(async () => {
    const callback = done.current;
    done.current = null;
    clearInterval(silence.current);
    const gen = generation.current;
    recognition.current?.stop();
    recognition.current = null;
    const audio = await stopRecording();
    micStop();
    setListening(false);
    if (!callback) return;
    const text = heard.current.trim();
    if (text) { callback({ kind: "heard", text }); return; }
    // No words from the browser: the server transcribes the recording.
    if (audio && profileId && audio.size > 2000 && (!Recognizer || failed.current)) {
      setTranscribing(true);
      const server = await transcribe(profileId, audio);
      setTranscribing(false);
      if (gen !== generation.current) return;
      if (server) { setTranscript(server); callback({ kind: "heard", text: server }); return; }
      callback(server === "" ? { kind: "nothing" } : { kind: "unavailable" });
      return;
    }
    callback(!Recognizer && !profileId ? { kind: "unavailable" } : { kind: "nothing" });
  }, [micStop, profileId, stopRecording]);

  const cancel = useCallback(() => {
    generation.current++;
    done.current = null;
    clearInterval(silence.current);
    recognition.current?.abort();
    recognition.current = null;
    const rec = recorder.current;
    recorder.current = null;
    if (rec && rec.state !== "inactive") { rec.onstop = null; rec.stop(); }
    micStop();
    setListening(false);
    setTranscribing(false);
  }, [micStop]);

  /** true when listening, false when the microphone failed, null when superseded (onDone is then never called). */
  const start = useCallback(async (onDone: (o: SpeechOutcome) => void): Promise<boolean | null> => {
    cancel();
    const gen = ++generation.current;
    heard.current = ""; failed.current = false; setTranscript("");
    const mic = await micStart();
    if (gen !== generation.current) return null;
    if (!mic) return mic;
    done.current = onDone;
    setListening(true);
    const stream = getStream();
    const type = recordingType();
    chunks.current = [];
    if (stream && type && profileId) {
      try {
        const rec = new MediaRecorder(stream, { mimeType: type });
        rec.ondataavailable = (e) => { if (e.data.size) chunks.current.push(e.data); };
        rec.start(250);
        recorder.current = rec;
      } catch { recorder.current = null; }
    }
    if (Recognizer) {
      const rec = new Recognizer();
      rec.lang = lang; rec.interimResults = true; rec.continuous = false;
      rec.onresult = (e) => {
        let text = "";
        for (let i = 0; i < e.results.length; i++) text += e.results[i][0].transcript;
        heard.current = text; setTranscript(text);
      };
      rec.onerror = (e) => { if (e.error !== "no-speech" && e.error !== "aborted") failed.current = true; };
      rec.onend = () => {
        if (recognition.current !== rec) return;
        // A failed recogniser with a recording keeps listening until a pause or a tap; the server transcribes it.
        if (failed.current && !heard.current.trim()) { recognition.current = null; if (!recorder.current) return; watchSilence(); return; }
        void finish();
      };
      recognition.current = rec;
      try { rec.start(); } catch { recognition.current = null; failed.current = true; watchSilence(); }
    } else {
      watchSilence();
    }
    return true;

    /** Without a recogniser: end after ~1.4 s of quiet once the person has spoken (or 12 s at most). */
    function watchSilence() {
      clearInterval(silence.current);
      let spoke = false, quiet = 0;
      const began = performance.now();
      silence.current = window.setInterval(() => {
        const l = level();
        if (l > 0.12) { spoke = true; quiet = 0; } else if (spoke) quiet += 100;
        if ((spoke && quiet > 1400) || performance.now() - began > 12000) void finish();
      }, 100);
    }
  }, [cancel, finish, getStream, lang, level, micStart, profileId]);

  useEffect(() => cancel, [cancel]);
  return { start, finish: () => void finish(), cancel, listening, transcribing, transcript, level, micError, supported: !!Recognizer || !!recordingType() };
}

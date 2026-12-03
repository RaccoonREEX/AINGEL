import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { analyserLevel, configureAnalyser } from "./useAudioLevel";
import type { LevelSource } from "./orb.types";
import { speechAudio, voice } from "../../api";

/**
 * Level of audio AINGEL plays through an <audio> element (e.g. a TTS provider's file or stream):
 * element -> MediaElementSource -> Analyser -> destination. Ready for ElevenLabs, WebRTC or HTML5 audio.
 */
export function useOutputAudioLevel() {
  const context = useRef<AudioContext | null>(null);
  const analyser = useRef<AnalyserNode | null>(null);
  const attached = useRef(new WeakSet<HTMLMediaElement>());
  const level = useMemo(() => analyserLevel(() => analyser.current), []);
  const attach = useCallback((element: HTMLMediaElement | null) => {
    if (!element || attached.current.has(element)) return;
    const ctx = context.current ?? (context.current = new AudioContext());
    if (ctx.state === "suspended") void ctx.resume().catch(() => {});
    let node = analyser.current;
    if (!node) {
      node = analyser.current = configureAnalyser(ctx.createAnalyser());
      node.connect(ctx.destination);
    }
    ctx.createMediaElementSource(element).connect(node);
    attached.current.add(element);
  }, []);
  useEffect(() => () => { void context.current?.close().catch(() => {}); }, []);
  return { attach, level };
}

/**
 * Browser speech synthesis exposes no audio samples, so the orb follows the real progress of the
 * voice instead: each spoken word boundary drives the level, which then releases smoothly.
 */
export function useSpeechSynthesisLevel(lang: string, rate = 1) {
  const [speaking, setSpeaking] = useState(false);
  const pulse = useRef({ at: 0, strength: 0 });
  const supported = typeof window !== "undefined" && "speechSynthesis" in window && "SpeechSynthesisUtterance" in window;
  const level: LevelSource = useMemo(() => () => {
    const { at, strength } = pulse.current;
    if (!at) return 0;
    const age = (performance.now() - at) / 1000;
    return strength * Math.max(0, 1 - age / 0.32);
  }, []);
  const stop = useCallback(() => {
    if (supported) window.speechSynthesis.cancel();
    pulse.current = { at: 0, strength: 0 };
    setSpeaking(false);
  }, [supported]);
  const speak = useCallback((text: string, onEnd?: () => void) => {
    if (!supported) return false;
    const utterance = new SpeechSynthesisUtterance(text);
    utterance.lang = lang;
    utterance.rate = rate;
    utterance.onstart = () => { setSpeaking(true); pulse.current = { at: performance.now(), strength: 0.55 }; };
    utterance.onboundary = (e) => {
      const word = text.slice(e.charIndex, e.charIndex + (e.charLength || 6));
      pulse.current = { at: performance.now(), strength: Math.min(0.95, 0.45 + word.length * 0.06) };
    };
    const done = () => { pulse.current = { at: 0, strength: 0 }; setSpeaking(false); onEnd?.(); };
    utterance.onend = done;
    utterance.onerror = done;
    window.speechSynthesis.cancel();
    window.speechSynthesis.speak(utterance);
    return true;
  }, [lang, rate, supported]);
  useEffect(() => () => { if (supported) window.speechSynthesis.cancel(); }, [supported]);
  return { speak, stop, speaking, supported, level };
}

/**
 * AINGEL's voice: the server's ElevenLabs voice when available (real audio level for the orb), the browser's
 * speech synthesis otherwise. Same contract as useSpeechSynthesisLevel.
 */
export function useAingelVoice(profileId: string, lang: string, rate = 1) {
  const synth = useSpeechSynthesisLevel(lang, rate);
  const output = useOutputAudioLevel();
  const audio = useRef<HTMLAudioElement | null>(null);
  const job = useRef<{ abort: AbortController; url?: string } | null>(null);
  const [playing, setPlaying] = useState(false);
  const usingAudio = useRef(false);

  const halt = useCallback(() => {
    if (job.current) { job.current.abort.abort(); if (job.current.url) URL.revokeObjectURL(job.current.url); job.current = null; }
    if (audio.current) { audio.current.onended = null; audio.current.onerror = null; audio.current.pause(); }
    usingAudio.current = false;
    setPlaying(false);
  }, []);
  const stop = useCallback(() => { halt(); synth.stop(); }, [halt, synth]);

  const speak = useCallback((text: string, onEnd?: () => void) => {
    stop();
    if (!voice.available) return synth.speak(text, onEnd);
    const current = { abort: new AbortController() } as { abort: AbortController; url?: string };
    job.current = current;
    usingAudio.current = true;
    setPlaying(true);
    void speechAudio(profileId, text, current.abort.signal).then((blob) => {
      if (job.current !== current) return;
      if (!blob) { usingAudio.current = false; setPlaying(false); job.current = null; if (!synth.speak(text, onEnd)) onEnd?.(); return; }
      const el = audio.current ?? (audio.current = new Audio());
      try { output.attach(el); } catch { /* analyser optional */ }
      current.url = URL.createObjectURL(blob);
      el.src = current.url;
      el.playbackRate = rate;
      const done = () => { if (job.current === current) { URL.revokeObjectURL(current.url!); job.current = null; usingAudio.current = false; setPlaying(false); onEnd?.(); } };
      el.onended = done; el.onerror = done;
      el.play().catch(() => { if (job.current === current) { job.current = null; usingAudio.current = false; setPlaying(false); if (!synth.speak(text, onEnd)) onEnd?.(); } });
    });
    return true;
  }, [profileId, rate, stop, synth, output]);

  const level: LevelSource = useMemo(() => () => (usingAudio.current ? output.level() : synth.level()), [output, synth]);
  useEffect(() => () => halt(), [halt]);
  return { speak, stop, speaking: playing || synth.speaking, supported: voice.available || synth.supported, level };
}

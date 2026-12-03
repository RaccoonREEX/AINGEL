import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { analyserLevel, configureAnalyser } from "./useAudioLevel";

export type LiveVoice = "aingel" | "gemini";
export type LiveEvents = {
  heard: (text: string) => void;
  said: (text: string) => void;
  turn: () => void;
  interrupted: () => void;
  tool: (name: string, id?: string, result?: string) => void;
  error: (code: string) => void;
  closed: () => void;
};

const b64 = (buffer: ArrayBuffer) => {
  let s = "";
  const bytes = new Uint8Array(buffer);
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(s);
};

/**
 * Live conversation with Gemini Live through AINGEL's server (/ws/live/). The microphone streams as PCM16 16 kHz;
 * Gemini's own voice (24 kHz) plays here only with voice "gemini" — with "aingel" the caller speaks the transcript
 * with ElevenLabs. Camera frames are sent with sendFrame() (about one per second is all Gemini uses).
 */
export function useGeminiLive(profileId: string, voice: LiveVoice, events: LiveEvents) {
  const [status, setStatus] = useState<"off" | "connecting" | "live">("off");
  const ws = useRef<WebSocket | null>(null);
  const mic = useRef<{ stream: MediaStream; ctx: AudioContext; node: AudioWorkletNode } | null>(null);
  const out = useRef<{ ctx: AudioContext; gain: GainNode; analyser: AnalyserNode; next: number; sources: Set<AudioBufferSourceNode> } | null>(null);
  const micAnalyser = useRef<AnalyserNode | null>(null);
  const ev = useRef(events); ev.current = events;
  const voiceRef = useRef(voice); voiceRef.current = voice;
  const micLevel = useMemo(() => analyserLevel(() => micAnalyser.current), []);
  const outLevel = useMemo(() => analyserLevel(() => out.current?.analyser), []);

  const flushPlayback = useCallback(() => {
    const o = out.current;
    if (!o) return;
    o.sources.forEach((s) => { try { s.stop(); } catch { /* already ended */ } });
    o.sources.clear();
    o.next = o.ctx.currentTime;
  }, []);

  const play = useCallback((data: ArrayBuffer) => {
    if (voiceRef.current !== "gemini") return;
    let o = out.current;
    if (!o) {
      const ctx = new AudioContext({ sampleRate: 24000 });
      const gain = ctx.createGain();
      const analyser = configureAnalyser(ctx.createAnalyser());
      gain.connect(analyser); analyser.connect(ctx.destination);
      o = out.current = { ctx, gain, analyser, next: 0, sources: new Set() };
    }
    if (o.ctx.state === "suspended") void o.ctx.resume();
    const pcm = new Int16Array(data);
    const buffer = o.ctx.createBuffer(1, pcm.length, 24000);
    const ch = buffer.getChannelData(0);
    for (let i = 0; i < pcm.length; i++) ch[i] = pcm[i] / 32768;
    const src = o.ctx.createBufferSource();
    src.buffer = buffer; src.connect(o.gain);
    const at = Math.max(o.ctx.currentTime + 0.03, o.next);
    src.start(at);
    o.next = at + buffer.duration;
    o.sources.add(src);
    src.onended = () => o!.sources.delete(src);
  }, []);

  const release = useCallback(() => {
    mic.current?.stream.getTracks().forEach((t) => t.stop());
    mic.current?.node.disconnect();
    void mic.current?.ctx.close().catch(() => {});
    mic.current = null; micAnalyser.current = null;
    flushPlayback();
    void out.current?.ctx.close().catch(() => {});
    out.current = null;
  }, [flushPlayback]);

  const stop = useCallback(() => {
    const socket = ws.current;
    ws.current = null;
    if (socket && socket.readyState === WebSocket.OPEN) socket.send(JSON.stringify({ type: "stop" }));
    socket?.close();
    release();
    setStatus("off");
  }, [release]);

  const start = useCallback(async (): Promise<"ok" | "mic" | "socket"> => {
    if (ws.current) return "ok";
    setStatus("connecting");
    let stream: MediaStream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
    } catch { setStatus("off"); return "mic"; }
    const ctx = new AudioContext({ sampleRate: 16000 });
    await ctx.audioWorklet.addModule("/pcm-worklet.js");
    const source = ctx.createMediaStreamSource(stream);
    const analyser = configureAnalyser(ctx.createAnalyser());
    const node = new AudioWorkletNode(ctx, "aingel-pcm");
    source.connect(analyser); source.connect(node);
    mic.current = { stream, ctx, node }; micAnalyser.current = analyser;

    const socket = new WebSocket(`${location.protocol === "https:" ? "wss:" : "ws:"}//${location.host}/ws/live/`);
    socket.binaryType = "arraybuffer";
    ws.current = socket;
    return await new Promise((resolve) => {
      let settled = false;
      const done = (r: "ok" | "socket") => { if (!settled) { settled = true; resolve(r); } };
      socket.onopen = () => socket.send(JSON.stringify({ type: "start", profile: profileId }));
      socket.onmessage = (e) => {
        if (e.data instanceof ArrayBuffer) { play(e.data); return; }
        let m: { type: string; text?: string; name?: string; id?: string; result?: string; code?: string };
        try { m = JSON.parse(e.data); } catch { return; }
        if (m.type === "ready") {
          setStatus("live");
          node.port.onmessage = (msg) => { if (msg.data instanceof ArrayBuffer && socket.readyState === WebSocket.OPEN) socket.send(msg.data); };
          void ctx.resume();
          done("ok");
        } else if (m.type === "heard" && m.text) ev.current.heard(m.text);
        else if (m.type === "said" && m.text) ev.current.said(m.text);
        else if (m.type === "turn") ev.current.turn();
        else if (m.type === "interrupted") { flushPlayback(); ev.current.interrupted(); }
        else if (m.type === "tool" && m.name) ev.current.tool(m.name, m.id, m.result);
        else if (m.type === "error") { ev.current.error(m.code || "live_unavailable"); done("socket"); }
        else if (m.type === "closed") { /* followed by close */ }
      };
      socket.onclose = () => {
        if (ws.current === socket) { ws.current = null; release(); setStatus("off"); ev.current.closed(); }
        done("socket");
      };
    });
  }, [play, profileId, release, flushPlayback]);

  /** A camera frame (JPEG blob, ~768 px). */
  const sendFrame = useCallback(async (jpeg: Blob) => {
    const socket = ws.current;
    if (!socket || socket.readyState !== WebSocket.OPEN) return;
    socket.send(JSON.stringify({ type: "video", data: b64(await jpeg.arrayBuffer()) }));
  }, []);
  const sendText = useCallback((text: string) => {
    ws.current?.readyState === WebSocket.OPEN && ws.current.send(JSON.stringify({ type: "text", text }));
  }, []);
  const toolResult = useCallback((id: string, name: string, result: string) => {
    ws.current?.readyState === WebSocket.OPEN && ws.current.send(JSON.stringify({ type: "tool_result", id, name, result }));
  }, []);
  /** The Gemini voice is still arriving/playing (for the orb). */
  const speaking = useCallback(() => !!out.current && out.current.next > out.current.ctx.currentTime, []);

  useEffect(() => () => stop(), [stop]);
  return { status, start, stop, sendFrame, sendText, toolResult, flushPlayback, micLevel, outLevel, speaking };
}

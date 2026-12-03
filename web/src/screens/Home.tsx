import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { api, APIError } from "../api";
import AingelOrb, { type OrbState } from "../components/aingel/AingelOrb";
import { useSpeechInput, type SpeechOutcome } from "../components/aingel/useSpeechInput";
import { useAingelVoice } from "../components/aingel/useOutputAudioLevel";
import { useCamera } from "../components/aingel/useCamera";
import { useScreen } from "../components/aingel/useScreen";
import { useGeminiLive, type LiveVoice } from "../components/aingel/useGeminiLive";
import { searchUrl, siteUrl, useBrowserControl, type BrowserCommand } from "../components/aingel/useBrowserControl";
import { HandIcon } from "../components/aingel/HandIcon";
import { useCommunication } from "../Communication";
import { useMediaQuery } from "../useMediaQuery";
import { greetingKey, initials, longDate, summarizeToday } from "../today";
import type { WithProfile } from "../ui";
import type { CareMessage, Located, Memory, Routine, Scene } from "../types";

type Card = { time?: string; title: string; meta: string };
type Source = { title: string; url: string; source: string; downloaded_at: string };
/** Where an answer came from; "model" turns come from Gemini. */
type Origin = "local" | "model" | "mock" | "vision" | "notice";
type Answer = {
  text: ReactNode;
  spoken: string;
  cards?: Card[];
  memory?: { lead: string; value: string; meta: string; note: string };
  source: string;
  link?: Source | null;
  web?: { url: string; title: string }[];
  excerpt?: string | null;
  origin: Origin;
  offerLocal?: boolean;
  /** An app feature the model asked to use instead of (or as well as) answering in text. */
  action?: Action | null;
};
type Exchange = { id: number; question: string; answer: Answer | null };
type Action = { name: string; arguments?: Record<string, unknown> | null };
type ConversationReply = {
  mode: "gemini" | "mock"; model: string | null; text: string; source: Source | null; excerpt: string | null;
  provenance: { model: string | null; retrieval: "medlineplus" | "web" | null; personalized?: boolean };
  citations?: { url: string; title: string }[];
  action?: Action | null;
};
/** Features of this web app the model may trigger (backend assistance.conversation actions). */
const BROWSER_ACTIONS = ["open_website", "search_web", "play_video", "control_media", "read_page", "click_on_page", "browser_navigate"];
const ACTIONS = [...BROWSER_ACTIONS, "describe_surroundings", "describe_screen", "describe_image", "find_object", "open_sign_translator", "start_continuous_watch", "stop_continuous_watch"];

const MicIcon = ({ size = 28 }: { size?: number }) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="#fff" strokeWidth="1.8" strokeLinecap="round" aria-hidden="true"><rect x="9" y="3" width="6" height="11" rx="3" /><path d="M5.5 11a6.5 6.5 0 0 0 13 0" /><path d="M12 17.5V21" /></svg>
);
const Check = ({ size = 12 }: { size?: number }) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="#fff" strokeWidth="3.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M5 12.5l4.5 4.5L19 7.5" /></svg>
);
/** 3a eyes button: two pills, navy off / gold on a navy disc. */
function EyesButton({ on, label, onClick }: { on: boolean; label: string; onClick: () => void }) {
  return (
    <button type="button" className={`round-btn${on ? " is-on" : ""}`} aria-pressed={on} aria-label={label} title={label} onClick={onClick}>
      <span className="eyes-glyph"><i /><i /></span>
    </button>
  );
}
const LiveIcon = ({ size = 22 }: { size?: number }) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true"><path d="M4 10v4M8 7v10M12 4v16M16 7v10M20 10v4" /></svg>
);
const ScreenIcon = ({ size = 22 }: { size?: number }) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><rect x="3" y="4" width="18" height="12" rx="2" /><path d="M8 20h8M12 16v4" /></svg>
);
const PictureIcon = ({ size = 22 }: { size?: number }) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><rect x="3" y="4" width="18" height="16" rx="2" /><circle cx="9" cy="10" r="1.8" /><path d="m21 16-5-5-9 9" /></svg>
);
/** Any image the person pastes, drops or opens, scaled to what the server accepts (JPEG, at most 2000 px). */
async function shrinkImage(file: Blob): Promise<Blob | null> {
  try {
    const bitmap = await createImageBitmap(file);
    const scale = Math.min(1, 2000 / Math.max(bitmap.width, bitmap.height));
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(bitmap.width * scale); canvas.height = Math.round(bitmap.height * scale);
    const ctx = canvas.getContext("2d")!;
    ctx.fillStyle = "#fff"; ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    bitmap.close();
    return await new Promise((resolve) => canvas.toBlob((b) => resolve(b), "image/jpeg", 0.9));
  } catch { return null; }
}
const MAX_MODEL_PAIRS = 5;
/** The server rejects conversations whose turns add up to more (conversation_request_invalid). */
const MAX_TURN_CHARS = 8000;

/** 1b / 1c on the web and 1f / 1g / 1h on phones, wired to the real routines, messages and memories. */
export default function Home({ profile, t, locale, run, busy, date, onOpenToday, onOpenSigns, initialQuestion }: WithProfile & { onOpenToday: () => void; onOpenSigns: () => void; initialQuestion?: string }) {
  const es = locale === "es-EC";
  const L = (a: string, b: string) => (es ? a : b);
  const mobile = useMediaQuery("(max-width: 760px)");
  const { value: communication } = useCommunication(profile.id);
  const speech = useSpeechInput(profile.locale, profile.id);
  const tts = useAingelVoice(profile.id, profile.locale, communication?.pace === "slow" ? 0.8 : 1);
  const camera = useCamera();
  // The person's own screen as AINGEL's eyes (describe it, or show it in the live conversation).
  const screen = useScreen();
  // A picture the person pasted (Ctrl+V), dropped or opened (Ctrl+O): what «¿qué ves aquí?» is about.
  const [picture, setPicture] = useState<Blob | null>(null);
  const [pictureUrl, setPictureUrl] = useState("");
  const pictureRef = useRef<Blob | null>(null); pictureRef.current = picture;
  const pictureInput = useRef<HTMLInputElement>(null);
  // The browser, through the AINGEL extension; Alt+Shift+A in any tab brings AINGEL back and makes it listen.
  const listenRef = useRef<() => void>(() => {});
  const browser = useBrowserControl(() => listenRef.current());
  // A press that sends, buys or deletes waits for the person's «sí».
  const pendingClick = useRef("");
  // True right after AINGEL described the picture: the next question looks at it again («¿y las orejas?»).
  const pictureTalk = useRef(false);
  /* ---------- Live conversation (Gemini Live) ---------- */
  const [liveVoice, setLiveVoice] = useState<LiveVoice>(() => { try { return (localStorage.getItem("aingel-live-voice") as LiveVoice) || "aingel"; } catch { return "aingel"; } });
  const liveTurn = useRef<{ id: number; question: string; said: string; pending: string; open: boolean } | null>(null);
  const liveQueue = useRef<string[]>([]);
  const liveTalking = useRef(false);
  const speakQueued = () => {
    if (liveTalking.current) return;
    const sentence = liveQueue.current.shift();
    if (!sentence) return;
    liveTalking.current = true;
    setPhase("speaking");
    const go = tts.speak(sentence, () => { liveTalking.current = false; if (!liveQueue.current.length) setPhase("idle"); speakQueued(); });
    if (!go) { liveTalking.current = false; speakQueued(); }
  };
  const liveUpdate = (t: NonNullable<typeof liveTurn.current>) => {
    const answer = t.said.trim() ? { text: t.said.trim(), spoken: t.said.trim(), origin: "model" as const, source: "" } : null;
    setThread((all) => all.some((x) => x.id === t.id) ? all.map((x) => (x.id === t.id ? { ...x, question: t.question.trim(), answer } : x)) : [...all, { id: t.id, question: t.question.trim(), answer }]);
  };
  const liveOpenTurn = () => {
    let t = liveTurn.current;
    if (!t || !t.open) { t = liveTurn.current = { id: nextId.current++, question: "", said: "", pending: "", open: true }; }
    return t;
  };
  const live = useGeminiLive(profile.id, liveVoice, {
    heard: (text) => {
      const t = liveTurn.current;
      // A new question starts once AINGEL has said something in the current turn.
      const cur = t && t.open && !t.said ? t : (liveTurn.current = { id: nextId.current++, question: "", said: "", pending: "", open: true });
      cur.question += text;
      liveUpdate(cur);
      if (!liveTalking.current) setPhase("listening");
    },
    said: (text) => {
      const t = liveOpenTurn();
      t.said += text;
      liveUpdate(t);
      if (liveVoiceRef.current === "aingel") {
        t.pending += text;
        const parts = t.pending.match(/[^.!?¡¿]*[.!?]+["»”]?\s*/g);
        if (parts) {
          const done = parts.join("");
          t.pending = t.pending.slice(done.length);
          parts.map((x) => x.trim()).filter(Boolean).forEach((x) => liveQueue.current.push(x));
          speakQueued();
        }
      } else setPhase("speaking");
    },
    turn: () => {
      const t = liveTurn.current;
      if (!t) return;
      if (liveVoiceRef.current === "aingel" && t.pending.trim()) { liveQueue.current.push(t.pending.trim()); t.pending = ""; speakQueued(); }
      if (t.said) t.open = false;
    },
    interrupted: () => {
      liveQueue.current = []; liveTalking.current = false; tts.stop();
      if (liveTurn.current) liveTurn.current.open = false;
      setPhase("listening");
    },
    tool: (name, id) => {
      if (name === "open_sign_translator" && id) { live.toolResult(id, name, "ok"); later(400, () => { live.stop(); camera.stop(); setVision(false); onOpenSigns(); }); }
      if (name === "stop_live" && id) { live.toolResult(id, name, "ok"); later(4000, () => live.stop()); }
    },
    error: (code) => setNotice(code === "meta_quota_exceeded" ? L("Se acabó el límite de uso por hoy.", "Today's usage limit was reached.") : L("No pude conectar en vivo. Inténtalo otra vez.", "I couldn't connect live. Try again.")),
    closed: () => { liveQueue.current = []; liveTalking.current = false; setPhase("idle"); },
  });
  const liveVoiceRef = useRef(liveVoice); liveVoiceRef.current = liveVoice;
  const liveOn = live.status !== "off";
  const toggleLive = async () => {
    if (liveOn) { live.stop(); tts.stop(); liveQueue.current = []; liveTalking.current = false; setPhase("idle"); return; }
    clearTimers(); tts.stop(); speech.cancel(); setNotice("");
    setPhase("thinking");
    const r = await live.start();
    if (r === "mic") { setNotice(L("Permite el micrófono en el navegador.", "Allow the microphone in your browser.")); setPhase("idle"); }
    else if (r !== "ok") setPhase("idle");
    else { setPhase("listening"); setComposerOpen(true); }
  };
  const chooseVoice = (v: LiveVoice) => {
    setLiveVoice(v); try { localStorage.setItem("aingel-live-voice", v); } catch { /* optional */ }
    if (v === "gemini") { liveQueue.current = []; liveTalking.current = false; tts.stop(); } else live.flushPlayback();
  };
  const [phase, setPhase] = useState<OrbState>("idle");
  const [thread, setThread] = useState<Exchange[]>([]);
  const [notice, setNotice] = useState("");
  const [draft, setDraft] = useState("");
  const [routines, setRoutines] = useState<Routine[]>([]);
  const [messages, setMessages] = useState<CareMessage[]>([]);
  const [tick, setTick] = useState(0);
  const [autoRead, setAutoRead] = useState(true);
  const [seeking, setSeeking] = useState("");
  const [vision, setVision] = useState(false);
  // Continuous watching: AINGEL looks every few seconds and speaks only when something changes.
  const [watching, setWatching] = useState(false);
  const watch = useRef({ last: "", people: "", thumb: null as Uint8ClampedArray | null, sentAt: 0 });
  const timers = useRef<number[]>([]);
  // Bumped when the person clears, stops or leaves: answers still in flight for an older turn are dropped.
  const turn = useRef(0);
  const composer = useRef<HTMLInputElement>(null);
  const threadEnd = useRef<HTMLDivElement>(null);
  const nextId = useRef(1);
  const phaseRef = useRef(phase); phaseRef.current = phase;
  // Firefox / Safari fallback: while the server transcribes the recording, AINGEL is thinking.
  useEffect(() => { if (speech.transcribing && phaseRef.current === "listening") setPhase("thinking"); }, [speech.transcribing]);
  useEffect(() => {
    setThread([]); setDraft("");
    turn.current++;
  }, [profile.id]);
  const reduced = !!profile.preferences.reduced_motion;
  const name = communication?.preferred_name || profile.display_name.split(" ")[0];
  const base = `profiles/${profile.id}/`;

  const load = useCallback(async () => {
    const [r, m] = await Promise.all([
      api<Routine[]>(base + "routines/").catch(() => [] as Routine[]),
      api<CareMessage[]>(base + "messages/").catch(() => [] as CareMessage[]),
    ]);
    setRoutines(r); setMessages(m);
  }, [base]);
  useEffect(() => { void load(); const id = window.setInterval(() => setTick((x) => x + 1), 30000); return () => clearInterval(id); }, [load]);
  const today = useMemo(() => summarizeToday(routines, profile.timezone), [routines, profile.timezone, tick]);
  const lastMessage = useMemo(() => [...messages].sort((a, b) => b.created_at.localeCompare(a.created_at))[0], [messages]);

  const clearTimers = () => { timers.current.forEach(clearTimeout); timers.current = []; };
  const later = (ms: number, fn: () => void) => timers.current.push(window.setTimeout(fn, ms));
  const settle = (state: OrbState, ms: number) => { setPhase(state); later(ms, () => setPhase("idle")); };
  useEffect(() => () => { turn.current++; clearTimers(); }, []);
  useEffect(() => {
    document.documentElement.classList.toggle("focus-mode", phase === "listening");
    return () => document.documentElement.classList.remove("focus-mode");
  }, [phase]);
  useEffect(() => { threadEnd.current?.scrollIntoView({ block: "end", behavior: reduced ? "auto" : "smooth" }); }, [thread, reduced]);

  const hhmm = (at: string) => at.slice(0, 5);
  const time = (iso: string) => new Intl.DateTimeFormat(locale, { hour: "2-digit", minute: "2-digit", hourCycle: "h23", timeZone: profile.timezone }).format(new Date(iso));
  const localSource = L("Respuesta local de AINGEL", "Local AINGEL answer");

  /** Local answers from the person's own routines, messages and memories. */
  const local = async (question: string): Promise<Answer | null> => {
    // Only the app's own intents are answered here; anything else («¿Dónde queda el hospital?», «¿Qué debo hacer
    // si me duele el pecho?») falls through to general().
    const q = " " + question.toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, "").replace(/[¿?¡!.,;:"«»“”]/g, " ").replace(/\s+/g, " ").trim() + " ";
    if (/ (donde (deje|puse|guarde|vi|quedo|quedaron) |donde (esta|estan) (mi|mis) |where (did i (leave|put|see)|(is|are) my) )/.test(q)) {
      const entity = question.replace(/[¿?¡!.]/g, " ")
        .replace(/^\s*(d[oó]nde)\s+(dej[eé]|vi|est[aá]n?|puse|qued[oó]|quedaron|guard[eé])\s+((mis|mi|el|la|los|las|un|una)\s+)?/i, "")
        .replace(/^\s*where\s+(did\s+i\s+(leave|put|see)|is|are|were)\s+((my|the|a)\s+)?/i, "")
        .replace(/\s*(este objeto|this object)\s*/i, "").trim();
      if (!entity) return { text: L("¿Qué objeto quieres encontrar? Por ejemplo: «¿Dónde dejé mis llaves?».", "Which object are you looking for? For example: “Where did I leave my keys?”"), spoken: L("¿Qué objeto quieres encontrar?", "Which object are you looking for?"), source: L("Recuerdos confirmados", "Confirmed memories"), origin: "local" };
      if (!profile.permissions.memories) return { text: t("noAccess"), spoken: t("noAccess"), source: L("Permisos del perfil", "Profile permissions"), origin: "local" };
      setPhase("searching");
      const result = await api<{ evidence?: Memory }>(base + "ask/", "POST", { tool: "search_memory", entity });
      const ev = result.evidence;
      if (!ev) {
        const text = L(`No tengo registrado dónde está «${entity}».`, `I have nothing saved about where “${entity}” is.`);
        return { text, spoken: text, source: L("Recuerdos confirmados · sin coincidencias", "Confirmed memories · no match"), origin: "local" };
      }
      const value = `${ev.entity.charAt(0).toUpperCase() + ev.entity.slice(1)}, ${ev.location}.`;
      return {
        text: null, spoken: `${L("La última observación registrada indica", "The last recorded observation says")}: ${value}`,
        memory: { lead: L("La última observación registrada indica", "The last recorded observation says"), value, meta: `${date(ev.observed_at)} · ${L("registrado por", "recorded by")} ${ev.author}`, note: "" },
        source: L("Recuerdos confirmados", "Confirmed memories"), origin: "local",
      };
    }
    if (/ (que tengo (que hacer )?(para )?hoy|que (hay|me toca) (para )?hoy|mi agenda|mis rutinas|mis pendientes|what do i (have|need to do)( to do)? today|what('s| is) on my (agenda|schedule)|my (agenda|routines|schedule)) /.test(q)) {
      const items = await api<Routine[]>(base + "routines/");
      setRoutines(items);
      const s = summarizeToday(items, profile.timezone);
      if (!s.list.length) { const text = L("Hoy no tienes rutinas programadas.", "You have no routines scheduled today."); return { text, spoken: text, source: L("Tus rutinas guardadas · respuesta estructurada local", "Your saved routines · local structured answer"), origin: "local" }; }
      const after = s.next ? s.list.find((x) => !x.confirmed_today && x.at > s.next!.at) : null;
      const lead = L(`Hoy tienes ${s.list.length} rutinas y ya completaste ${s.done}.`, `You have ${s.list.length} routines today and have completed ${s.done}.`);
      const nextText = s.next ? L(`${s.next.title.charAt(0).toLowerCase() + s.next.title.slice(1)} a las ${hhmm(s.next.at)}`, `${s.next.title} at ${hhmm(s.next.at)}`) : "";
      const afterText = after ? L(` Después tienes ${after.title} a las ${hhmm(after.at)}.`, ` After that: ${after.title} at ${hhmm(after.at)}.`) : "";
      return {
        text: s.next ? <>{lead} {L("La próxima es ", "Next is ")}<b>{nextText}</b>.{afterText}</> : <>{lead} {L("No te quedan rutinas pendientes.", "Nothing left to do.")}</>,
        spoken: s.next ? `${lead} ${L("La próxima es", "Next is")} ${nextText}.${afterText}` : `${lead} ${L("No te quedan rutinas pendientes.", "Nothing left to do.")}`,
        cards: [s.next, after].filter((x): x is Routine => !!x).map((x) => ({ time: hhmm(x.at), title: x.title, meta: x.instructions || t(x.category as never) })),
        source: L("Tus rutinas guardadas · respuesta estructurada local", "Your saved routines · local structured answer"), origin: "local",
      };
    }
    if (/ (que me (han|ha) dicho|que me dijeron|mis mensajes|(ultimo|ultimos|nuevo|nuevos) mensajes?|tengo mensajes|what have i been told|what have people told me|my (latest |last |new )?messages?|(any|new) messages) /.test(q)) {
      const items = (await api<CareMessage[]>(base + "messages/")).sort((a, b) => b.created_at.localeCompare(a.created_at));
      setMessages(items);
      if (!items.length) { const text = t("noMessages"); return { text, spoken: text, source: L("Mensajes de tu círculo", "Messages from your circle"), origin: "local" }; }
      const m = items[0];
      const text = L(`Tu último mensaje es de ${m.author}: «${m.body}»`, `Your latest message is from ${m.author}: “${m.body}”`);
      return {
        text, spoken: text,
        cards: items.slice(0, 2).map((x) => ({ time: time(x.created_at), title: x.body, meta: x.author })),
        source: L("Mensajes de tu círculo · con autor y fecha", "Messages from your circle · with author and date"), origin: "local",
      };
    }
    // Only a bare plea for support; «ayúdame a entender…» is a general question.
    if (/^ (necesito (apoyo|ayuda)( por favor)?|ayudame( por favor)?|ayuda|help( me)?( please)?|i need (support|help)) $/.test(q)) {
      const text = t(communication?.distress === "contact_caregiver" ? "supportCaregiverResponse" : "supportQuietResponse");
      return { text: <>{text} </>, spoken: text, source: L("Respuesta local de apoyo", "Local support response"), origin: "local" };
    }
    return null;
  };

  /** General questions go to Gemini, with MedlinePlus and web search when needed. */
  const general = async (question: string, history: Exchange[]): Promise<Answer> => {
    let pairs = history.filter((x) => (x.answer?.origin === "model" || x.answer?.origin === "vision") && x.question).slice(-MAX_MODEL_PAIRS);
    const build = () => [
      ...pairs.flatMap((x) => [{ role: "user", text: x.question.slice(0, 1000) }, { role: "assistant", text: x.answer!.spoken.slice(0, 1000) }]),
      { role: "user", text: question.slice(0, 1000) },
    ];
    let turns = build();
    // Oldest pairs go first until the whole conversation fits the server's cap.
    while (pairs.length && turns.reduce((n, x) => n + x.text.length, 0) > MAX_TURN_CHARS) { pairs = pairs.slice(1); turns = build(); }
    try {
      // The title of the page AINGEL controls in the browser, so «toca Enviar» is understood as about it.
      const page = browser.available ? await browser.run({ kind: "status" }, 3000) : null;
      const reply = await api<ConversationReply>(base + "conversation/", "POST", {
        turns, actions: ACTIONS, ...(page?.ok && page.title ? { browser_page: page.title.slice(0, 200) } : {}),
      });
      const retrieval = reply.provenance.retrieval === "medlineplus";
      if (reply.mode === "mock") {
        return {
          text: reply.text, spoken: reply.excerpt ? `${reply.text} ${reply.excerpt}` : reply.text, excerpt: reply.excerpt, link: reply.source,
          source: retrieval ? L("Modo de prueba · texto de MedlinePlus, sin modelo", "Test mode · MedlinePlus text, no model") : L("Modo de prueba · sin modelo", "Test mode · no model"),
          origin: "mock", action: reply.action ?? null,
        };
      }
      return {
        text: reply.text, spoken: reply.text, link: reply.source, web: reply.citations ?? [], origin: "model", action: reply.action ?? null,
        source: retrieval ? "MedlinePlus" : "",
      };
    } catch (e) {
      const text = e instanceof APIError && e.status === 429
        ? L("Dame un minuto y vuelve a preguntar.", "Give me a minute and ask again.")
        : L("No pude responder ahora. Inténtalo otra vez.", "I couldn't answer right now. Try again.");
      return { text, spoken: text, source: localSource, origin: "notice", offerLocal: true };
    }
  };

  const respond = (id: number, answer: Answer | null) => {
    setThread((all) => all.map((x) => (x.id === id ? { ...x, answer } : x)));
    if (!answer) { settle("confused", 3200); return; }
    if (autoRead && tts.speak(answer.spoken, () => { if (phaseRef.current === "speaking") setPhase("idle"); })) setPhase("speaking");
    else setPhase("idle");
  };

  const lastQuestion = useRef("");
  const ask = async (question: string, viaVoice: boolean) => {
    clearTimers(); tts.stop();
    const text = question.trim();
    if (!text) return;
    lastQuestion.current = text;
    const id = nextId.current++;
    const history = thread;
    setThread((all) => [...all, { id, question: text, answer: null }]);
    setNotice("");
    setPhase("thinking");
    const started = performance.now();
    const gen = turn.current;
    let answer: Answer | null;
    if (pendingClick.current) {
      const label = pendingClick.current;
      pendingClick.current = "";
      if (/^(s[ií]|dale|hazlo|confirmo|claro|ok|okay|de acuerdo|yes|sure|go ahead)(?=$|[\s,.!])/i.test(text)) {
        const r = await browser.run({ kind: "click", target: label, confirmed: true });
        if (gen !== turn.current) return;
        const said = r.ok ? L(`Listo, toqué «${r.label}».`, `Done, I pressed “${r.label}”.`) : L("No pude tocarlo.", "I couldn't press it.");
        later(0, () => respond(id, { text: said, spoken: said, source: "", origin: "model" }));
        return;
      }
    }
    // «Toca X», «presiona X», «haz clic en X»: straight to the page, no model needed.
    const press = browser.available && text.match(/^(?:aingel,?\s+)?(?:toca|toc[aá]|presiona|pulsa|aprieta|haz clic en|haz click en|dale clic a|dale click a|clic en|click on|press|tap)\s+(?:el |la |en )?(?:bot[oó]n |enlace |link )?(.{1,120}?)[.!?]*$/i);
    // «Toca una canción de…» means play music, not press a button.
    if (press && !/^(una? |la |el |algo de )?(canci[oó]n|m[uú]sica|video|tema|algo|song|music)/i.test(press[1])) {
      await browserAct({ name: "click_on_page", arguments: { target: press[1] } }, id, gen);
      return;
    }
    try {
      const own = await local(text);
      if (!own && pictureTalk.current && pictureRef.current && (await describePicture(text, false, id, true))) return;
      if (gen !== turn.current) return;
      answer = own ?? (await general(text, history));
      if (!answer.action) pictureTalk.current = false;
    }
    catch (e) {
      if (gen !== turn.current) return;
      setNotice(e instanceof APIError && e.status === 403 ? t("noAccess") : t("errorGeneric"));
      setThread((all) => all.filter((x) => x.id !== id));
      settle("retrying", 2200);
      return;
    }
    // Cleared, stopped or left while waiting: a timer scheduled now could no longer be cancelled.
    if (gen !== turn.current) return;
    if (answer.action && (await act(answer.action, id, gen))) return;
    if (gen !== turn.current) return;
    const final = answer.spoken.trim() || answer.memory ? answer : null;
    later(Math.max(0, 600 - (performance.now() - started)), () => respond(id, final));
  };

  /** Opens sites, plays videos, pauses, reads and presses links through the extension; without it, does what a page can. */
  const browserAct = async (action: Action, id: number, gen: number) => {
    const arg = (k: string) => (typeof action.arguments?.[k] === "string" ? (action.arguments[k] as string).trim().slice(0, 200) : "");
    const say = (text: string, link?: { url: string; title: string }) => later(0, () => respond(id, {
      text, spoken: text, source: "", origin: "model", link: link ? { url: link.url, title: link.title, source: "", downloaded_at: "" } : null,
    }));
    const tell = (text: string) => {
      // The first time AINGEL acts in the browser it says how to call it back from any tab.
      let told = false; try { told = localStorage.getItem("aingel-shortcut-told") === "1"; localStorage.setItem("aingel-shortcut-told", "1"); } catch { /* optional */ }
      return told ? text : text + L(" Para hablarme desde cualquier pestaña, presiona Alt, Shift y A.", " To talk to me from any tab, press Alt, Shift and A.");
    };
    let url = "", name = "";
    if (action.name === "open_website") ({ url, name } = siteUrl(arg("site")));
    if (action.name === "search_web") { url = searchUrl(arg("query"), arg("where")); name = arg("query"); }
    if (action.name === "play_video" && !browser.available) { url = searchUrl(arg("query"), "youtube"); name = arg("query"); }
    if (!browser.available) {
      if (url) {
        const w = window.open(url, "_blank");
        if (w) { w.opener = null; say(L(`Abrí ${name}. Con la extensión de AINGEL podría manejarlo por ti.`, `I opened ${name}. With the AINGEL extension I could run it for you.`)); }
        else say(L(`Aquí está ${name}. Para que yo abra y maneje páginas, instala la extensión de AINGEL desde Personalizar.`, `Here is ${name}. To let me open and run pages, install the AINGEL extension from Personalize.`), { url, title: name });
      } else say(L("Para eso necesito la extensión de AINGEL en tu navegador. Se instala desde Personalizar.", "I need the AINGEL browser extension for that. Install it from Personalize."));
      return;
    }
    setPhase(action.name === "read_page" ? "thinking" : "searching");
    let command: BrowserCommand;
    if (url && action.name !== "play_video") command = { kind: "open", url };
    else if (action.name === "play_video") command = { kind: "play", query: arg("query") };
    else if (action.name === "control_media") command = { kind: "media", command: arg("command") };
    else if (action.name === "read_page") command = { kind: "read" };
    else if (action.name === "click_on_page") command = { kind: "click", target: arg("target") };
    else command = { kind: "navigate", command: arg("command") };
    const r = await browser.run(command);
    if (gen !== turn.current) return;
    const failed = (): string => ({
      no_page: L("No tengo ninguna página abierta. Dime qué abrir.", "There's no page open. Tell me what to open."),
      not_found: action.name === "play_video" ? L("No encontré ese video.", "I couldn't find that video.") : L(`No encontré «${arg("target")}» en la página.`, `I couldn't find “${arg("target")}” on the page.`),
      no_media: L("No hay nada reproduciéndose en esa página.", "Nothing is playing on that page."),
      no_next: L("Esta página no tiene un siguiente video.", "This page has no next video."),
      no_ad: L("No hay un anuncio para saltar ahora.", "There's no ad to skip right now."),
      blocked: L("Esa página no me deja entrar.", "That page doesn't let me in."),
    } as Record<string, string>)[r.error || ""] ?? L("No pude hacerlo en el navegador.", "I couldn't do it in the browser.");
    if (r.needsConfirm) { pendingClick.current = r.needsConfirm; say(L(`¿Seguro que toco «${r.needsConfirm}»? Di sí para confirmar.`, `Should I press “${r.needsConfirm}”? Say yes to confirm.`)); return; }
    if (!r.ok) { say(failed()); return; }
    if (action.name === "read_page") {
      try {
        const reply = await api<{ text: string }>("page/", "POST", { profile: profile.id, locale: profile.locale, title: r.page!.title.slice(0, 300), url: /^https?:/.test(r.page!.url) ? r.page!.url.slice(0, 2000) : "", text: r.page!.text, question: arg("question") });
        if (gen === turn.current) say(reply.text);
      } catch { if (gen === turn.current) say(L("No pude leer la página. Inténtalo otra vez.", "I couldn't read the page. Try again.")); }
      return;
    }
    const media: Record<string, string> = {
      pause: L("Pausado.", "Paused."), play: L("Sigue.", "Playing."), next: L("Siguiente.", "Next."), previous: L("Anterior.", "Previous."),
      louder: L("Más fuerte.", "Louder."), quieter: L("Más bajo.", "Quieter."), mute: L("Silenciado.", "Muted."), unmute: L("Con sonido.", "Sound on."),
      forward: L("Adelanté diez segundos.", "Skipped ahead ten seconds."), rewind: L("Regresé diez segundos.", "Went back ten seconds."), skip_ad: L("Salté el anuncio.", "Skipped the ad."),
    };
    if (action.name === "open_website") say(tell(name === "YouTube" ? L("Abrí YouTube. ¿Qué video quieres que ponga?", "I opened YouTube. Which video should I play?") : L(`Abrí ${name}.`, `I opened ${name}.`)));
    else if (action.name === "search_web") say(tell(L(`Busqué «${name}». ¿Quieres que te lea los resultados?`, `I searched “${name}”. Shall I read the results?`)));
    else if (action.name === "play_video") say(tell(L(`Pongo «${r.title}».`, `Playing “${r.title}”.`)));
    else if (action.name === "control_media") say(media[arg("command")] ?? L("Listo.", "Done."));
    else if (action.name === "click_on_page") say(L(`Toqué «${r.label}».`, `I pressed “${r.label}”.`));
    else say({ back: L("Regresé.", "Went back."), forward: L("Adelante.", "Forward."), reload: L("Recargué la página.", "Reloaded."), close: L("Cerré la pestaña.", "Closed the tab.") }[arg("command")] ?? L("Listo.", "Done."));
  };

  /** Runs the app feature the model chose for this turn. true when it took the turn over (no text bubble is shown). */
  const act = async (action: Action, id: number, gen: number) => {
    if (BROWSER_ACTIONS.includes(action.name)) { await browserAct(action, id, gen); return true; }
    const raw = action.arguments?.object_name;
    const objectName = typeof raw === "string" ? raw.trim().slice(0, 80) : "";
    if (action.name === "open_sign_translator") { camera.stop(); setVision(false); setWatching(false); onOpenSigns(); return true; }
    if (action.name === "stop_continuous_watch") {
      setWatching(false);
      later(0, () => respond(id, { text: L("Dejé de vigilar.", "I stopped watching."), spoken: L("Dejé de vigilar.", "I stopped watching."), source: "", origin: "local" }));
      return true;
    }
    if (action.name === "start_continuous_watch") {
      const ready = (vision && camera.active) || (await openEyes());
      if (gen !== turn.current) return true;
      if (!ready) { setThread((all) => all.filter((x) => x.id !== id)); setPhase("idle"); return true; }
      startWatching();
      const text = L("Estoy vigilando. Te aviso cuando algo cambie.", "I'm watching. I'll tell you when something changes.");
      later(0, () => respond(id, { text, spoken: text, source: "", origin: "local" }));
      return true;
    }
    if (action.name === "describe_image") {
      const focus = typeof action.arguments?.focus === "string" ? action.arguments.focus.trim().slice(0, 200) : "";
      // The psychology-practice reading only when the person named it; «interpreta este dibujo» means describe the strokes.
      const psychological = action.arguments?.psychological === true && /psic|proyect|test|htp|machover|figura humana|psych|projective/i.test(lastQuestion.current);
      await describePicture(focus, psychological, id);
      return true;
    }
    if (action.name === "describe_screen") {
      // Browsers only share the screen right after a tap: by voice it works once the screen is already shared.
      if (!screen.active && (await screen.start()) !== true) {
        const text = L("Toca el botón de pantalla para compartirla y te la describo.", "Tap the screen button to share it and I'll describe it.");
        later(0, () => respond(id, { text, spoken: text, source: "", origin: "local" }));
        return true;
      }
      if (gen !== turn.current) return true;
      await look(undefined, id, true);
      return true;
    }
    if (action.name !== "describe_surroundings" && !(action.name === "find_object" && objectName)) return false;
    // Like the eyes button: open the camera first when it is not on yet.
    const ready = (vision && camera.active) || (await openEyes());
    if (gen !== turn.current) return true;
    if (!ready) { setThread((all) => all.filter((x) => x.id !== id)); setPhase("idle"); return true; }
    if (objectName) setSeeking(objectName);
    await look(action.name === "find_object" ? objectName : undefined, id);
    return true;
  };

  const onHeard = (outcome: SpeechOutcome) => {
    if (outcome.kind === "heard") { void ask(outcome.text, true); return; }
    if (outcome.kind === "unavailable") {
      setPhase("idle");
      setNotice(L("No pude entender la voz. Escribe tu pregunta.", "I couldn't understand the speech. Type your question."));
      later(50, () => composer.current?.focus());
      return;
    }
    settle("confused", 3200);
  };

  listenRef.current = () => {
    if (liveOn) return;
    const p = phaseRef.current;
    if (p === "idle" || p === "happy" || p === "confused" || p === "speaking") { tts.stop(); setPhase("idle"); later(150, () => void micRef.current()); }
  };
  const micRef = useRef<() => Promise<void>>(async () => {});
  const onMic = async () => {
    if (liveOn) { void toggleLive(); return; }
    if (phase === "listening") { speech.finish(); return; }
    if (phase !== "idle" && phase !== "confused" && phase !== "happy") {
      // Stop: the answer still on its way is dropped, with its unanswered question.
      turn.current++; clearTimers(); tts.stop(); speech.cancel(); setThread((all) => all.filter((x) => x.answer)); setPhase("idle"); return;
    }
    clearTimers(); tts.stop(); setNotice("");
    const started = await speech.start(onHeard);
    if (started) setPhase("listening");
    else if (started === false) { setNotice(L("No se pudo acceder al micrófono. Revisa el permiso del navegador.", "Couldn't access the microphone. Check the browser permission.")); settle("retrying", 1800); }
  };

  micRef.current = onMic;

  /** Opens the camera like the eyes button; false (with a notice if it failed) when it isn't on. */
  const openEyes = async () => {
    setVision(true); setNotice("");
    const opened = await camera.start();
    if (opened === true) return true;
    if (opened) { // null: stopped or superseded meanwhile, nothing to report
      setVision(false);
      setNotice(opened === "denied" ? L("Permite la cámara en el navegador.", "Allow the camera in your browser.") : L("No encontré una cámara.", "No camera found."));
    }
    return false;
  };
  const toggleScreen = async () => {
    if (screen.active) { screen.stop(); return; }
    setNotice("");
    const r = await screen.start();
    if (r === "unavailable") setNotice(L("Este navegador no puede compartir la pantalla.", "This browser can't share the screen."));
  };
  const toggleVision = async () => {
    if (vision) { camera.stop(); setVision(false); setWatching(false); return; }
    await openEyes();
  };

  /** One capture of the frame, described by Gemini. `existing` answers a turn already in the thread. */
  const look = async (objectName?: string, existing?: number, fromScreen = false) => {
    if (!existing && !(fromScreen ? screen.active : camera.active)) return;
    const gen = turn.current;
    const id = existing ?? nextId.current++;
    const question = objectName ? L(`Busca: ${objectName}`, `Find: ${objectName}`) : fromScreen ? L("Describe mi pantalla", "Describe my screen") : L("Describe lo que ves", "Describe what you see");
    if (!existing) setThread((all) => [...all, { id, question, answer: null }]);
    setPhase(objectName ? "searching" : "thinking");
    const image = fromScreen ? await screen.capture(2000, 0.9) : await camera.capture();
    if (gen !== turn.current) return;
    if (!image) { setThread((all) => all.filter((x) => x.id !== id)); setNotice(t("errorGeneric")); settle("retrying", 1800); return; }
    const form = new FormData();
    form.append("image", image, "frame.jpg");
    form.append("locale", profile.locale);
    form.append("profile", profile.id);
    if (fromScreen) form.append("kind", "screen");
    else if (!objectName) form.append("family", "true");
    if (objectName) form.append("object_name", objectName);
    try {
      let answer: Answer;
      if (objectName) {
        const result = await api<Located>("locate/", "POST", form);
        const sides = result.matches.map((m) => ({ left: L("a la izquierda", "on the left"), right: L("a la derecha", "on the right"), center: L("al centro", "in the centre") })[m.horizontal]);
        const text = result.mode === "mock"
          ? L("Modo de prueba: no se analizó la imagen.", "Test mode: the image was not analysed.")
          : sides.length ? L(`Veo ${sides.length} posible(s) ${objectName}: ${sides.join(", ")}.`, `I see ${sides.length} possible ${objectName}: ${sides.join(", ")}.`) : L(`No encontré ${objectName} en esta imagen.`, `I didn't find ${objectName} in this image.`);
        answer = { text, spoken: text, origin: "vision", source: "" };
      } else {
        const result = await api<Scene>("scene/", "POST", form);
        const said = [result.people_line, result.text].filter(Boolean).join(" ");
        answer = { text: said, spoken: said, origin: "vision", source: "" };
      }
      if (gen === turn.current) respond(id, answer);
    } catch (e) {
      if (gen !== turn.current) return;
      const text = L("No pude ver la imagen. Inténtalo otra vez.", "I couldn't read the image. Try again.");
      respond(id, { text, spoken: text, source: localSource, origin: "notice" });
    }
  };

  /** Describes the opened picture (or the shared screen, or the camera when it is on): what it is and how it is drawn. */
  const describePicture = async (focus = "", psychological = false, existing?: number, followUp = false): Promise<boolean> => {
    const gen = turn.current;
    const id = existing ?? nextId.current++;
    if (!existing) setThread((all) => [...all, { id, question: focus || L("Describe esta imagen", "Describe this picture"), answer: null }]);
    const image = pictureRef.current ?? (screen.active ? await screen.capture(2000, 0.9) : vision && camera.active ? await camera.capture(2000, 0.92) : null);
    if (gen !== turn.current) return true;
    if (!image) {
      if (followUp) return false;
      const text = L("Pega la imagen con Control V, arrástrala aquí o ábrela con Control O. También puedo verla en tu pantalla o con la cámara.",
        "Paste the picture with Control V, drop it here or open it with Control O. I can also see it on your screen or with the camera.");
      later(0, () => respond(id, { text, spoken: text, source: "", origin: "local" }));
      return true;
    }
    setPhase("thinking");
    const form = new FormData();
    form.append("image", image, "picture.jpg");
    form.append("locale", profile.locale);
    form.append("profile", profile.id);
    try {
      let said: string;
      if (psychological) {
        form.append("test", "auto");
        const r = await api<{ summary: string; integration: string }>("drawing/", "POST", form);
        said = [r.summary, r.integration].filter(Boolean).join(" ");
      } else {
        form.append("kind", "drawing");
        if (focus) form.append("focus", focus);
        const r = await api<Scene & { about_picture?: boolean }>("scene/", "POST", form);
        if (r.about_picture === false) return false;
        said = r.text;
      }
      pictureTalk.current = true;
      if (gen === turn.current) respond(id, { text: said, spoken: said, origin: "vision", source: "" });
      return true;
    } catch (e) {
      if (followUp) return false;
      if (gen !== turn.current) return true;
      const text = e instanceof APIError && e.status === 429 ? L("Dame un minuto y vuelve a preguntar.", "Give me a minute and ask again.") : L("No pude ver la imagen. Inténtalo otra vez.", "I couldn't read the image. Try again.");
      respond(id, { text, spoken: text, source: localSource, origin: "notice" });
      return true;
    }
  };
  const takePicture = async (file: File | Blob | null | undefined) => {
    if (!file || !file.type.startsWith("image/")) return;
    const image = await shrinkImage(file);
    if (!image) { setNotice(L("No pude abrir esa imagen.", "I couldn't open that picture.")); return; }
    setPicture(image); setNotice(""); pictureTalk.current = false;
    const text = L("Tengo la imagen. Pregúntame qué hay.", "I have the picture. Ask me about it.");
    if (autoRead && phaseRef.current === "idle" && tts.speak(text, () => { if (phaseRef.current === "speaking") setPhase("idle"); })) setPhase("speaking");
  };
  const takePictureRef = useRef(takePicture); takePictureRef.current = takePicture;
  useEffect(() => {
    if (!picture) { setPictureUrl(""); return; }
    const url = URL.createObjectURL(picture);
    setPictureUrl(url);
    return () => URL.revokeObjectURL(url);
  }, [picture]);
  // Ctrl+V pastes a picture (also a file copied in the file explorer), Ctrl+O opens one, and pictures can be dropped.
  useEffect(() => {
    const onPaste = (e: ClipboardEvent) => {
      const file = Array.from(e.clipboardData?.files ?? []).find((f) => f.type.startsWith("image/"));
      if (file) { e.preventDefault(); void takePictureRef.current(file); }
    };
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && e.key.toLowerCase() === "o") { e.preventDefault(); pictureInput.current?.click(); }
    };
    const onDragOver = (e: DragEvent) => { if (e.dataTransfer?.types.includes("Files")) e.preventDefault(); };
    const onDrop = (e: DragEvent) => {
      const file = Array.from(e.dataTransfer?.files ?? []).find((f) => f.type.startsWith("image/"));
      if (file) { e.preventDefault(); void takePictureRef.current(file); }
    };
    document.addEventListener("paste", onPaste);
    document.addEventListener("keydown", onKey);
    window.addEventListener("dragover", onDragOver);
    window.addEventListener("drop", onDrop);
    return () => {
      document.removeEventListener("paste", onPaste); document.removeEventListener("keydown", onKey);
      window.removeEventListener("dragover", onDragOver); window.removeEventListener("drop", onDrop);
    };
  }, []);

  const startWatching = () => { watch.current = { last: "", people: "", thumb: null, sentAt: 0 }; setWatching(true); };

  useEffect(() => {
    if (!watching || !camera.active) return;
    let stop = false, timer = 0;
    const tick = async () => {
      if (stop) return;
      const w = watch.current;
      const thumb = camera.thumbnail();
      let diff = 255;
      if (thumb && w.thumb) { let sum = 0; for (let i = 0; i < thumb.length; i++) sum += Math.abs(thumb[i] - w.thumb[i]); diff = sum / thumb.length; }
      const idle = phaseRef.current === "idle" || phaseRef.current === "happy" || phaseRef.current === "confused";
      if (thumb && idle && (diff > 6 || Date.now() - w.sentAt > 30000)) {
        w.thumb = thumb; w.sentAt = Date.now();
        const image = await camera.capture();
        if (image && !stop) {
          const form = new FormData();
          form.append("image", image, "frame.jpg");
          form.append("locale", profile.locale);
          form.append("profile", profile.id);
          form.append("family", "true");
          if (w.last) form.append("previous", w.last.slice(-600));
          const r = await api<Scene>("scene/", "POST", form).catch(() => null);
          if (r && !stop) {
            const line = r.people_line || "";
            const newPeople = line && line !== w.people ? line : "";
            w.people = line;
            const changed = r.changed !== false && !!r.text;
            if (changed) w.last = (w.last ? w.last + " " : "") + r.text;
            const said = [newPeople, changed ? r.text : ""].filter(Boolean).join(" ");
            if (said && idle) {
              const id = nextId.current++;
              setThread((all) => [...all, { id, question: "", answer: null }]);
              respond(id, { text: said, spoken: said, origin: "vision", source: "" });
            }
          }
        }
      }
      if (!stop) timer = window.setTimeout(() => void tick(), 2500);
    };
    void tick();
    return () => { stop = true; clearTimeout(timer); };
  }, [watching, camera.active]);

  useEffect(() => {
    const eye = screen.active ? screen : vision && camera.active ? camera : null;
    if (live.status !== "live" || !eye) return;
    // The shared screen needs more pixels than the camera for Gemini to read its text.
    const id = window.setInterval(async () => { const jpeg = await eye.capture(screen.active ? 1280 : 768, 0.7); if (jpeg) void live.sendFrame(jpeg); }, 1000);
    return () => clearInterval(id);
  }, [live.status, vision, camera.active, screen.active]);
  useEffect(() => {
    if (live.status !== "live" || !picture) return;
    void live.sendFrame(picture);
    live.sendText(L("[AINGEL] La persona abrió esta imagen. Descríbela cuando te lo pida.", "[AINGEL] The person opened this picture. Describe it when they ask."));
  }, [live.status, picture]);
  useEffect(() => {
    if (live.status !== "live" || liveVoice !== "gemini") return;
    const id = window.setInterval(() => {
      if (live.speaking()) { if (phaseRef.current !== "speaking") setPhase("speaking"); }
      else if (phaseRef.current === "speaking") setPhase("listening");
    }, 200);
    return () => clearInterval(id);
  }, [live.status, liveVoice]);

  useEffect(() => { if (initialQuestion) void ask(initialQuestion, false); }, []);
  useEffect(() => () => camera.stop(), []);

  const confirmNext = (item: Routine) => run(async () => {
    await api(`${base}routines/${item.id}/confirm/`, "POST");
    await load();
    clearTimers(); settle("happy", 3000);
  });

  const clearConversation = () => { turn.current++; clearTimers(); tts.stop(); speech.cancel(); setThread([]); setNotice(""); setPhase("idle"); };

  const status: Record<OrbState, string> = {
    idle: watching ? L("AINGEL está vigilando", "AINGEL is watching") : vision ? L("AINGEL está mirando", "AINGEL is looking") : L("Estoy aquí para ayudar.", "I'm here to help."),
    listening: L("AINGEL está escuchando", "AINGEL is listening"),
    thinking: L("AINGEL está pensando", "AINGEL is thinking"),
    searching: L("AINGEL está buscando", "AINGEL is searching"),
    speaking: L("AINGEL está respondiendo", "AINGEL is answering"),
    retrying: L("AINGEL lo intenta de nuevo", "AINGEL is trying again"),
    happy: L("¡Listo!", "Done!"),
    confused: L("No entendí bien. ¿Puedes repetirlo?", "I didn't quite get that. Can you say it again?"),
  };
  const hint: Record<OrbState, string> = {
    idle: vision ? L("Apunta hacia lo que quieres que vea", "Point at what you want me to see") : L("Toca para hablar", "Tap to talk"), listening: L("Toca para terminar", "Tap to finish"),
    thinking: L("Un momento…", "One moment…"), searching: L("Un momento…", "One moment…"),
    speaking: L("Toca para detener", "Tap to stop"), retrying: L("Un momento…", "One moment…"),
    happy: L("Toca para hablar", "Tap to talk"), confused: L("Toca para hablar", "Tap to talk"),
  };
  const busyPhase = phase !== "idle" && phase !== "happy" && phase !== "confused";
  const level = liveOn
    ? (phase === "speaking" ? (liveVoice === "gemini" ? live.outLevel : tts.level) : live.micLevel)
    : phase === "listening" ? speech.level : phase === "speaking" ? tts.level : undefined;
  const micButton = (size: "lg" | "sm") => (
    <button type="button" className={`mic-btn mic-btn--${size}`} onClick={() => void onMic()} aria-label={hint[phase]}>
      {busyPhase ? <span className="mic-stop" /> : <MicIcon size={size === "lg" ? 28 : 22} />}
    </button>
  );
  const suggestions = [L("¿Qué tengo que hacer hoy?", "What do I need to do today?"), L("¿Dónde vi este objeto?", "Where did I see this object?"), L("¿Qué me han dicho?", "What have I been told?")];
  const greeting = { morning: L("Buenos días", "Good morning"), afternoon: L("Buenas tardes", "Good afternoon"), evening: L("Buenas noches", "Good evening") }[greetingKey(profile.timezone)];
  const dateText = longDate(locale, profile.timezone);
  const next = today.next;
  const nextIn = today.minutesUntil;
  const nextLabel = nextIn === null ? "" : nextIn > 0 ? (nextIn < 60 ? L(`en ${nextIn} min`, `in ${nextIn} min`) : L(`en ${Math.floor(nextIn / 60)} h ${nextIn % 60} min`, `in ${Math.floor(nextIn / 60)} h ${nextIn % 60} min`)) : nextIn === 0 ? L("ahora", "now") : L("pendiente", "overdue");
  const askOther = (q: string) => {
    if (q === suggestions[1]) { setDraft(L("¿Dónde dejé mis ", "Where did I leave my ")); openComposer(); return; }
    void ask(q, false);
  };
  const [composerOpen, setComposerOpen] = useState(false);
  const openComposer = () => { setComposerOpen(true); later(50, () => composer.current?.focus()); };
  const inConversation = liveOn || ((thread.length > 0 || composerOpen) && phase !== "listening");
  const listeningMobile = mobile && phase === "listening";
  const eyesLabel = vision ? L("Dejar de mirar", "Stop looking") : L("Dejar que AINGEL vea", "Let AINGEL see");
  const handLabel = L("Traducir lengua de señas", "Sign language translation");

  const orb = (size: number) => (
    <div className={`orb-window${vision ? " is-vision" : ""}`} style={{ width: size, height: size }}>
      <video ref={camera.bind} className={`orb-camera${camera.mirrored ? " orb-camera--mirror" : ""}`} muted playsInline aria-hidden="true" />
      <AingelOrb size={size} state={phase} audioLevel={level} reducedMotion={reduced} vision={vision && camera.active} background={vision ? "#ffffff" : undefined} />
    </div>
  );
  const topButtons = (
    <div className="top-actions">
      <button type="button" className="round-btn" aria-label={handLabel} title={handLabel} onClick={() => { camera.stop(); setVision(false); onOpenSigns(); }}><HandIcon size={22} color="#092E66" /></button>
      <EyesButton on={vision} label={eyesLabel} onClick={() => void toggleVision()} />
      <button type="button" className={`round-btn${picture ? " is-on" : ""}`} aria-label={L("Abrir una imagen (Control O)", "Open a picture (Control O)")} title={L("Imagen", "Picture")} onClick={() => pictureInput.current?.click()}><PictureIcon /></button>
      <input ref={pictureInput} type="file" accept="image/*" hidden onChange={(e) => { void takePicture(e.target.files?.[0]); e.target.value = ""; }} />
      {screen.supported && <button type="button" className={`round-btn${screen.active ? " is-on" : ""}`} aria-pressed={screen.active} aria-label={screen.active ? L("Dejar de compartir la pantalla", "Stop sharing the screen") : L("Que AINGEL vea mi pantalla", "Let AINGEL see my screen")} title={L("Pantalla", "Screen")} onClick={() => void toggleScreen()}><ScreenIcon /></button>}
      <button type="button" className={`round-btn${liveOn ? " is-on" : ""}`} aria-pressed={liveOn} aria-label={liveOn ? L("Terminar conversación en vivo", "End live conversation") : L("Conversar en vivo", "Talk live")} title={L("En vivo", "Live")} onClick={() => void toggleLive()}><LiveIcon /></button>
    </div>
  );
  const livePanel = liveOn && (
    <div className="live-panel">
      <span className={`live-dot${live.status === "live" ? " is-on" : ""}`} />
      <span>{live.status === "connecting" ? L("Conectando…", "Connecting…") : screen.active ? L("En vivo · veo tu pantalla y te escucho", "Live · I can see your screen and hear you") : vision ? L("En vivo · te veo y te escucho", "Live · I can see and hear you") : L("En vivo · te escucho", "Live · I'm listening")}</span>
      <div className="seg" role="group" aria-label={L("Voz", "Voice")}>
        <button type="button" className={liveVoice === "aingel" ? "is-on" : ""} onClick={() => chooseVoice("aingel")}>AINGEL</button>
        <button type="button" className={liveVoice === "gemini" ? "is-on" : ""} onClick={() => chooseVoice("gemini")}>{L("Rápida", "Fast")}</button>
      </div>
      <button type="button" className="btn btn-outline btn-sm btn-pill" onClick={() => void toggleLive()}>{L("Terminar", "End")}</button>
    </div>
  );
  const picturePanel = picture && (
    <div className="vision-panel picture-panel">
      {pictureUrl && <img src={pictureUrl} alt={L("Imagen abierta", "Opened picture")} />}
      <div className="vision-actions">
        <button type="button" className="btn btn-primary btn-sm btn-pill" disabled={busyPhase} onClick={() => void describePicture()}>{L("Describir la imagen", "Describe the picture")}</button>
        <button type="button" className="btn btn-outline btn-sm btn-pill" onClick={() => { setPicture(null); pictureTalk.current = false; }}>{L("Quitar", "Remove")}</button>
      </div>
    </div>
  );
  const screenPanel = screen.active && (
    <div className="vision-panel">
      <div className="vision-actions">
        <button type="button" className="btn btn-primary btn-sm btn-pill" disabled={busyPhase} onClick={() => void look(undefined, undefined, true)}>{L("Describir mi pantalla", "Describe my screen")}</button>
        <button type="button" className="btn btn-outline btn-sm btn-pill" onClick={() => screen.stop()}>{L("Dejar de compartir", "Stop sharing")}</button>
      </div>
    </div>
  );
  const visionPanel = vision && camera.active && (
    <div className="vision-panel">
      <div className="vision-actions">
        <button type="button" className="btn btn-primary btn-sm btn-pill" disabled={busyPhase} onClick={() => void look()}>{L("Describir lo que ves", "Describe what you see")}</button>
        <form className="seek-form" onSubmit={(e) => { e.preventDefault(); const o = seeking.trim(); if (o) void look(o); }}>
          <input value={seeking} onChange={(e) => setSeeking(e.target.value)} maxLength={80} placeholder={L("Objeto a buscar", "Object to find")} aria-label={L("Objeto a buscar", "Object to find")} />
          <button className="btn btn-outline btn-sm btn-pill" disabled={busyPhase || !seeking.trim()}>{L("Buscar", "Find")}</button>
        </form>
        <button type="button" className={`btn btn-sm btn-pill ${watching ? "btn-gold" : "btn-outline"}`} aria-pressed={watching} onClick={() => (watching ? setWatching(false) : startWatching())}>{watching ? L("Dejar de vigilar", "Stop watching") : L("Vigilar", "Keep watching")}</button>
        {camera.canSwitch && <button type="button" className="btn btn-outline btn-sm btn-pill" disabled={busyPhase} onClick={() => void camera.switchCamera()}>{L("Cambiar cámara", "Switch camera")}</button>}
      </div>
    </div>
  );

  const answerView = (x: Exchange) => x.answer && (
    <div className="answer" aria-live="polite">
      {x.answer.memory ? (
        <div className="memory-card">
          <span className="memory-lead">{x.answer.memory.lead}</span>
          <span className="memory-value">{x.answer.memory.value}</span>
          <span className="memory-meta">{x.answer.memory.meta}</span>
        </div>
      ) : <p className="answer-text">{x.answer.text}</p>}
      {x.answer.excerpt && <blockquote className="answer-excerpt">{x.answer.excerpt}…</blockquote>}
      {!!x.answer.cards?.length && (
        <div className="answer-cards">
          {x.answer.cards.map((c, i) => (
            <div className="answer-card" key={i}>{c.time && <span className="answer-card-time">{c.time}</span>}<div><b>{c.title}</b><small>{c.meta}</small></div></div>
          ))}
        </div>
      )}
      {x.answer.offerLocal && (
        <div className="suggestions suggestions--inline">
          {[suggestions[0], suggestions[2]].map((s) => <button type="button" key={s} className="pill" disabled={busyPhase} onClick={() => void ask(s, false)}>{s}</button>)}
        </div>
      )}
      <div className="answer-foot">
        <span className="source">
          {x.answer.origin === "mock" && x.answer.source}
          {x.answer.link && <> <a href={x.answer.link.url} target="_blank" rel="noopener noreferrer">{x.answer.link.title}</a> ({x.answer.link.source})</>}
          {x.answer.web?.map((w) => <span key={w.url}> · <a href={w.url} target="_blank" rel="noopener noreferrer">{w.title}</a></span>)}
        </span>
        <div className="answer-actions">
          <button type="button" className="btn btn-outline btn-sm btn-pill" onClick={() => { if (tts.speak(x.answer!.spoken, () => setPhase("idle"))) setPhase("speaking"); }}>{L("Repetir", "Repeat")}</button>
          <button type="button" className="btn btn-primary btn-sm btn-pill" onClick={() => { tts.stop(); setPhase("idle"); }}>{L("Detener lectura", "Stop reading")}</button>
        </div>
      </div>
    </div>
  );

  const conversation = inConversation && (
    <div className="convo">
      <div className="convo-head">
        <div className="convo-tools">
          <button type="button" className="text-btn" onClick={() => { clearConversation(); setComposerOpen(false); }}>‹ {L("Inicio", "Home")}</button>
          {topButtons}
        </div>
        {orb(mobile ? 170 : 200)}
        <span role="status" aria-live="polite" className="convo-status">
          {(phase === "speaking" || phase === "thinking" || phase === "searching") && <span className={`dot dot--${phase === "speaking" ? "gold" : "blue"}`} />}
          {status[phase]}
        </span>
        {livePanel}
        {picturePanel}
        {screenPanel}
        {visionPanel}
      </div>
      <div className="convo-body">
        {thread.map((x) => (
          <div className="turn" key={x.id}>
            {x.question && <div className="bubble">{x.question}</div>}
            {answerView(x)}
          </div>
        ))}
        {notice && <p className="home-notice" role="alert">{notice}</p>}
        <div ref={threadEnd} />
      </div>
      <div className="convo-controls">
        <label className="switch-line"><input type="checkbox" checked={autoRead} onChange={(e) => { setAutoRead(e.target.checked); if (!e.target.checked) tts.stop(); }} />{L("Leer respuestas en voz alta", "Read answers aloud")}</label>
        {!!thread.length && <button type="button" className="text-btn" onClick={clearConversation}>{L("Borrar conversación", "Clear conversation")}</button>}
      </div>
      <form className="composer" onSubmit={(e) => { e.preventDefault(); const q = draft; setDraft(""); if (liveOn) { const t = { id: nextId.current++, question: q, said: "", pending: "", open: true }; liveTurn.current = t; liveUpdate(t); live.sendText(q); } else void ask(q, false); }}>
        <label className="sr-only" htmlFor="composer-input">{L("Pregunta", "Question")}</label>
        <input id="composer-input" ref={composer} value={draft} onChange={(e) => setDraft(e.target.value)} maxLength={1000} placeholder={L("Escribe o pulsa para hablar…", "Type or tap to talk…")} autoComplete="off" />
        {draft.trim()
          ? <button className="mic-btn mic-btn--sm" aria-label={L("Enviar", "Send")}><svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="#fff" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M5 12h14M13 6l6 6-6 6" /></svg></button>
          : micButton("sm")}
      </form>
    </div>
  );

  return (
    <div className={`home${inConversation ? " home--convo" : ""}${listeningMobile ? " home--focus" : ""}`}>
      <section className="home-center">
        {!inConversation ? (
          <>
            <div className="home-top">
              <span className="home-date">{dateText}</span>
              <div className="home-top-right">
                <span className="status-badge"><span className="dot dot--gold" />{profile.ready ? L("Círculo configurado", "Circle set up") : L("Círculo en borrador", "Circle in draft")}</span>
                {topButtons}
              </div>
            </div>
            <div className="home-top-mobile">
              <div><span className="home-hello">{L("Hola", "Hi")}, {name}</span><span className="home-date">{dateText}</span></div>
              {topButtons}
              <span className="avatar avatar--44">{initials(profile.display_name)}</span>
            </div>
            {listeningMobile && <span className="listen-pill" role="status"><span className="dot dot--blue" />{status.listening}</span>}
            <h1 className="home-greeting">{greeting}, {name}</h1>
            <div className="home-orb">{orb(mobile ? (listeningMobile ? 290 : 250) : 340)}</div>
            {listeningMobile
              ? <p className="listen-transcript">{speech.transcript || L("Te escucho", "I'm listening")}<span>…</span></p>
              : <p role="status" aria-live="polite" className="home-status">{status[phase]}</p>}
            {!mobile && phase === "listening" && <p className="listen-transcript-web" aria-live="polite">{speech.transcript}</p>}
            {picturePanel}
        {screenPanel}
            {visionPanel}
            <div className="home-mic">
              {micButton("lg")}
              <span className="home-hint">{hint[phase]}</span>
              {phase === "idle" && <button type="button" className="text-btn" onClick={openComposer}>{L("Prefiero escribir", "I'd rather type")}</button>}
            </div>
            {notice && <p className="home-notice" role="alert">{notice}</p>}
            <div className="suggestions">
              {suggestions.map((s) => <button type="button" key={s} className="pill" disabled={busyPhase} onClick={() => askOther(s)}>{s}</button>)}
            </div>
            {next && (
              <button type="button" className="next-mobile" onClick={onOpenToday}>
                <span><small>{L("SIGUIENTE", "NEXT")} · {hhmm(next.at)}</small><b>{next.title}</b></span>
                <span className="ring ring--gold" />
              </button>
            )}
          </>
        ) : conversation}
      </section>
      <aside className="today-panel" aria-label={t("dashboard")}>
        <div className="today-head"><h2>{t("dashboard")}</h2><span>{today.list.length ? L(`${today.done} de ${today.list.length} completadas`, `${today.done} of ${today.list.length} done`) : ""}</span></div>
        {next ? (
          <div className="next-card">
            <div className="next-card-top"><span>{L("SIGUIENTE", "NEXT")}</span><small>{nextLabel}</small></div>
            <div className="next-card-main"><b>{hhmm(next.at)}</b><span>{next.title}</span></div>
            {profile.permissions.configure && <button type="button" disabled={busy} onClick={() => void confirmNext(next)}>{L("Confirmar realización", "Confirm it's done")}</button>}
          </div>
        ) : (
          <div className="next-card next-card--empty"><span>{today.list.length ? L("Todo listo por hoy.", "All done for today.") : L("No hay rutinas para hoy.", "No routines today.")}</span></div>
        )}
        <div className="today-list">
          {today.list.filter((x) => x.id !== next?.id).slice(-5).map((r) => (
            <button type="button" className="today-row" key={r.id} onClick={onOpenToday}>
              <span className="today-time">{hhmm(r.at)}</span>
              <span className={`today-title${r.confirmed_today ? " is-done" : ""}`}>{r.title}</span>
              <span className={`ring${r.confirmed_today ? " ring--done" : ""}`}>{r.confirmed_today && <Check />}</span>
            </button>
          ))}
        </div>
        <div className="last-message">
          <span className="overline">{L("ÚLTIMO MENSAJE", "LATEST MESSAGE")}</span>
          {lastMessage ? (
            <>
              <p>{lastMessage.body}</p>
              <span>{lastMessage.author} · {time(lastMessage.created_at)}</span>
            </>
          ) : <p className="muted">{t("noMessages")}</p>}
        </div>
      </aside>
    </div>
  );
}

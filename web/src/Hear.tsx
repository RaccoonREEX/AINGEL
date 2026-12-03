import { useEffect, useRef, useState } from "react";
import type { translator } from "./i18n";
import type { Profile } from "./types";
import { useCommunication } from "./Communication";
import SignClips from "./SignClips";
import AingelOrb from "./components/aingel/AingelOrb";
import AingelHands3D from "./components/aingel/AingelHands3D";
import AingelSigner from "./components/aingel/AingelSigner";
import { HANDS_SPEED } from "./components/aingel/signData";
import { signName, type SignId } from "./components/aingel/signLexicon";
import { textToSigns } from "./components/aingel/signText";
import { useLiveCaptions } from "./components/aingel/useLiveCaptions";
import { useMediaQuery } from "./useMediaQuery";

/** Live captions of the people around, and AINGEL signing each finished sentence. */
export default function Hear({ profile, t }: { profile: Profile; t: ReturnType<typeof translator> }) {
  const es = profile.locale.toLowerCase().startsWith("es");
  const L = (a: string, b: string) => (es ? a : b);
  const { value: communication } = useCommunication(profile.id);
  const mobile = useMediaQuery("(max-width: 760px)");
  const [signing, setSigning] = useState(true);
  const [seq, setSeq] = useState<SignId[]>([]);
  const [playKey, setPlayKey] = useState(0);
  const [current, setCurrent] = useState(-1);
  const [hands3d, setHands3d] = useState(true);
  const queue = useRef<SignId[][]>([]);
  const playing = useRef(false);
  const signingRef = useRef(signing); signingRef.current = signing;
  const reduced = !!profile.preferences.reduced_motion;

  const playNext = () => {
    const next = queue.current.shift();
    if (!next) { playing.current = false; return; }
    playing.current = true;
    setSeq(next); setCurrent(-1); setPlayKey((k) => k + 1);
  };
  const live = useLiveCaptions(profile.locale, (text) => {
    if (!signingRef.current) return;
    void textToSigns(profile.id, text).then((r) => {
      if (!r?.seq.length) return;
      queue.current.push(r.seq);
      if (queue.current.length > 3) queue.current.splice(0, queue.current.length - 3);
      if (!playing.current) playNext();
    });
  }, profile.id);
  useEffect(() => () => { queue.current = []; }, []);

  const r = mobile ? 40 : 60, S = Math.round(r / 0.29), W = r * 6, H = Math.round(r * 5.3), cy = r * 2;
  const errorText = live.error === "unsupported" ? L("Este navegador no puede grabar audio.", "This browser can't record audio.")
    : live.error === "denied" ? L("Permite el micrófono en el navegador.", "Allow the microphone in your browser.")
    : live.error === "failed" ? L("Se cortó el reconocimiento. Sigo intentando.", "Recognition dropped. Still trying.") : "";

  return (
    <section className="panel hear">
      <div className="hear-stage">
        <div className="sign-avatar" style={{ width: W, height: H }}>
          <div className="orb-window" style={{ width: S, height: S, left: (W - S) / 2, top: cy - S / 2 }}>
            <AingelOrb size={S} state={live.running ? "listening" : "idle"} audioLevel={live.running ? live.level : undefined} reducedMotion={reduced} />
          </div>
          {hands3d
            ? <AingelHands3D width={W} height={H} cx={W / 2} cy={cy} r={r} seq={seq} playKey={playKey} speed={HANDS_SPEED} reducedMotion={reduced} onSign={(i) => { setCurrent(i); if (i < 0) playNext(); }} onUnavailable={() => setHands3d(false)} />
            : <AingelSigner width={W} height={H} cx={W / 2} cy={cy} r={r} seq={seq} playKey={playKey} speed={HANDS_SPEED} reducedMotion={reduced} onSign={(i) => { setCurrent(i); if (i < 0) playNext(); }} />}
        </div>
        {seq.length > 0 && <div className="sign-strip">{seq.map((id, i) => <span key={i} className={`sign-chip${i === current ? " is-on" : ""}`}>{signName(id, es)}</span>)}</div>}
      </div>
      <div className="actions hear-actions">
        {live.running
          ? <button type="button" className="btn btn-outline btn-pill" onClick={live.stop}>{t("hearStop")}</button>
          : <button type="button" className="btn btn-primary btn-pill" onClick={() => void live.start()}>{t("hearStart")}</button>}
        <label className="switch-line"><input type="checkbox" checked={signing} onChange={(e) => setSigning(e.target.checked)} />{L("Signar lo que escucho", "Sign what I hear")}</label>
        {live.captions.length > 0 && <button type="button" className="text-btn" onClick={live.clear}>{L("Borrar", "Clear")}</button>}
      </div>
      {errorText && <p role="alert" className="error">{errorText}</p>}
      <div className="captions" aria-live="polite" aria-label={t("hear")}>
        {live.captions.map((x) => <p key={x.id} className={x.final ? "final-caption" : "partial-caption"}>{x.text}</p>)}
      </div>
      <SignClips profile={profile} communication={communication} turns={live.captions} t={t} />
    </section>
  );
}

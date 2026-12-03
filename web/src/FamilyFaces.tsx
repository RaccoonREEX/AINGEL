import { useCallback, useEffect, useRef, useState } from "react";
import { api, APIError } from "./api";
import type { WithProfile } from "./ui";
import { useCamera } from "./components/aingel/useCamera";
import { useAingelVoice } from "./components/aingel/useOutputAudioLevel";
import { initials } from "./today";

type Person = { id: string; display_name: string; relationship: string; is_self: boolean; samples: number };
type Check = { faces: number; yaw?: number; pitch?: number; sharp?: boolean; size?: number };
type Found = { box: [number, number, number, number]; person: Omit<Person, "samples"> | null };
type Step = { es: string; en: string; ok: (c: Check, base: { pitch: number; side: number }) => boolean };

const RELATIONS_ES = ["Yo", "Hija", "Hijo", "Mamá", "Papá", "Pareja", "Hermana", "Hermano", "Nieta", "Nieto", "Amiga", "Amigo", "Cuidadora", "Cuidador"];
const RELATIONS_EN = ["Me", "Daughter", "Son", "Mum", "Dad", "Partner", "Sister", "Brother", "Granddaughter", "Grandson", "Friend", "Friend", "Carer", "Carer"];

/** Guided scan: front, both sides, chin up, chin down. Each pose is checked on the server (local OpenCV). */
const STEPS: Step[] = [
  { es: "Mira de frente a la cámara", en: "Look straight at the camera", ok: (c) => Math.abs(c.yaw!) < 0.12 },
  { es: "Gira un poco la cabeza hacia un lado", en: "Turn your head a little to one side", ok: (c) => Math.abs(c.yaw!) > 0.2 },
  { es: "Ahora hacia el otro lado", en: "Now to the other side", ok: (c, b) => Math.abs(c.yaw!) > 0.2 && Math.sign(c.yaw!) === -b.side },
  { es: "Sube un poco la barbilla", en: "Lift your chin a little", ok: (c, b) => c.pitch! < b.pitch - 0.08 && Math.abs(c.yaw!) < 0.2 },
  { es: "Baja un poco la barbilla", en: "Lower your chin a little", ok: (c, b) => c.pitch! > b.pitch + 0.08 && Math.abs(c.yaw!) < 0.2 },
];

async function frameOf(video: HTMLVideoElement, max: number): Promise<Blob | null> {
  if (!video.videoWidth) return null;
  const scale = Math.min(1, max / Math.max(video.videoWidth, video.videoHeight));
  const canvas = document.createElement("canvas");
  canvas.width = Math.round(video.videoWidth * scale); canvas.height = Math.round(video.videoHeight * scale);
  canvas.getContext("2d")!.drawImage(video, 0, 0, canvas.width, canvas.height);
  return new Promise((resolve) => canvas.toBlob((b) => resolve(b), "image/jpeg", 0.9));
}

/** People AINGEL recognises: family, friends, carers and the person themself. */
export default function FamilyFaces({ profile, locale }: WithProfile) {
  const es = locale === "es-EC";
  const L = (a: string, b: string) => (es ? a : b);
  const base = `profiles/${profile.id}/people/`;
  const [people, setPeople] = useState<Person[]>([]);
  const [mode, setMode] = useState<"list" | "add" | "scan" | "test">("list");
  const [name, setName] = useState("");
  const [relation, setRelation] = useState("");
  const [isSelf, setIsSelf] = useState(false);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const load = useCallback(async () => { setPeople(await api<Person[]>(base).catch(() => [])); }, [base]);
  useEffect(() => { void load(); }, [load]);

  const reset = () => { setName(""); setRelation(""); setIsSelf(false); setError(""); setMode("list"); };
  const save = async (images: Blob[]) => {
    setSaving(true); setError("");
    const form = new FormData();
    form.append("display_name", name.trim());
    form.append("relationship", isSelf ? "" : relation.trim());
    form.append("is_self", String(isSelf));
    images.forEach((b, i) => form.append("image", b, `face${i}.jpg`));
    try {
      await api(base, "POST", form);
      await load();
      reset();
    } catch (e) {
      const detail = e instanceof APIError ? JSON.stringify(e.detail) : "";
      setError(detail.includes("inconsistent") ? L("Las fotos parecen de personas distintas.", "The photos look like different people.")
        : detail.includes("clear_face") ? L("No vi una cara clara en las fotos.", "I couldn't see a clear face in the photos.")
        : L("No pude guardar a esta persona.", "I couldn't save this person."));
      setMode("add");
    } finally { setSaving(false); }
  };
  const remove = async (p: Person) => {
    if (!window.confirm(L(`¿Quitar a ${p.display_name}? AINGEL dejará de reconocerle.`, `Remove ${p.display_name}? AINGEL will stop recognising them.`))) return;
    await api(`${base}${p.id}/`, "DELETE").catch(() => {});
    await load();
  };
  const chooseRelation = (i: number) => {
    const label = (es ? RELATIONS_ES : RELATIONS_EN)[i];
    if (i === 0) { setIsSelf(true); setRelation(""); if (!name.trim()) setName(profile.display_name); }
    else { setIsSelf(false); setRelation(label); }
  };
  const ready = name.trim().length > 0 && (isSelf || relation.trim().length > 0);

  return (
    <section className="panel people">
      {mode === "list" && (
        <>
          <div className="people-head">
            <p className="hint">{L("AINGEL reconoce a estas personas cuando abre los ojos.", "AINGEL recognises these people when it opens its eyes.")}</p>
            <div className="actions">
              <button type="button" className="btn btn-primary btn-pill" onClick={() => setMode("add")}>{L("Agregar persona", "Add person")}</button>
              {people.length > 0 && <button type="button" className="btn btn-outline btn-pill" onClick={() => setMode("test")}>{L("Probar", "Try it")}</button>}
            </div>
          </div>
          {people.length === 0
            ? <p className="muted">{L("Todavía no hay nadie. Empieza por ti o por tu familia.", "No one yet. Start with yourself or your family.")}</p>
            : (
              <ul className="people-list">
                {people.map((p) => (
                  <li key={p.id} className="person-card">
                    <span className={`avatar avatar--44${p.is_self ? " avatar--self" : ""}`}>{initials(p.display_name)}</span>
                    <span className="person-text"><b>{p.display_name}</b><small>{p.is_self ? L("Tú", "You") : p.relationship}</small></span>
                    <button type="button" className="text-btn" onClick={() => void remove(p)}>{L("Quitar", "Remove")}</button>
                  </li>
                ))}
              </ul>
            )}
        </>
      )}

      {mode === "add" && (
        <form className="person-form" onSubmit={(e) => { e.preventDefault(); if (ready) setMode("scan"); }}>
          <h2>{L("¿Quién es?", "Who is it?")}</h2>
          <div className="relation-chips">
            {(es ? RELATIONS_ES : RELATIONS_EN).map((r, i) => (
              <button type="button" key={r + i} className={`pill${(i === 0 ? isSelf : !isSelf && relation === r) ? " is-on" : ""}`} onClick={() => chooseRelation(i)}>{r}</button>
            ))}
          </div>
          {!isSelf && <label className="input-field"><span>{L("Parentesco u otro", "Relationship or other")}</span>
            <input value={relation} onChange={(e) => setRelation(e.target.value)} maxLength={80} /></label>}
          <label className="input-field"><span>{L("Nombre", "Name")}</span>
            <input value={name} onChange={(e) => setName(e.target.value)} maxLength={100} autoFocus /></label>
          {error && <p className="error" role="alert">{error}</p>}
          <div className="actions">
            <button className="btn btn-primary btn-pill" disabled={!ready || saving}>{L("Escanear la cara", "Scan the face")}</button>
            <label className={`btn btn-outline btn-pill${!ready || saving ? " is-disabled" : ""}`}>
              {L("Subir fotos", "Upload photos")}
              <input type="file" accept="image/*" multiple hidden disabled={!ready || saving}
                onChange={(e) => { const files = Array.from(e.target.files || []).slice(0, 10); e.target.value = ""; if (files.length < 2) setError(L("Elige al menos 2 fotos de la misma persona.", "Choose at least 2 photos of the same person.")); else void save(files); }} />
            </label>
            <button type="button" className="text-btn" onClick={reset}>{L("Cancelar", "Cancel")}</button>
          </div>
          {saving && <p className="hint" role="status">{L("Guardando…", "Saving…")}</p>}
        </form>
      )}

      {mode === "scan" && <Scanner profileId={profile.id} locale={locale} who={name} onCancel={() => setMode("add")} onDone={(images) => void save(images)} />}
      {mode === "test" && <Tester profileId={profile.id} locale={locale} onClose={() => setMode("list")} />}
    </section>
  );
}

function Scanner({ profileId, locale, who, onCancel, onDone }: { profileId: string; locale: string; who: string; onCancel: () => void; onDone: (images: Blob[]) => void }) {
  const es = locale === "es-EC";
  const L = (a: string, b: string) => (es ? a : b);
  const camera = useCamera();
  const voice = useAingelVoice(profileId, locale);
  const video = useRef<HTMLVideoElement | null>(null);
  const [step, setStep] = useState(0);
  const [hint, setHint] = useState("");
  const [cameraError, setCameraError] = useState("");
  const [stalled, setStalled] = useState(false);
  const shots = useRef<Blob[]>([]);
  const baseline = useRef({ pitch: 0, side: 0 });
  const stepRef = useRef(0);
  const alive = useRef(true);

  useEffect(() => {
    alive.current = true;
    void camera.start("user").then((r) => { if (r !== true && r) setCameraError(r === "denied" ? L("Permite la cámara en el navegador.", "Allow the camera in your browser.") : L("No encontré una cámara.", "No camera found.")); });
    return () => { alive.current = false; camera.stop(); voice.stop(); };
  }, []);

  useEffect(() => {
    if (step >= STEPS.length) return;
    voice.speak(es ? STEPS[step].es : STEPS[step].en);
    setStalled(false);
    const t = window.setTimeout(() => setStalled(true), 12000);
    return () => clearTimeout(t);
  }, [step]);

  const finishStep = useCallback(async (check: Check) => {
    const s = stepRef.current;
    if (s === 0) baseline.current.pitch = check.pitch ?? 0;
    if (s === 1) baseline.current.side = Math.sign(check.yaw ?? 1) || 1;
    const shot = video.current ? await frameOf(video.current, 1280) : null;
    if (shot) shots.current.push(shot);
    stepRef.current = s + 1;
    setStep(s + 1);
    setHint("");
    if (s + 1 >= STEPS.length) { camera.stop(); onDone(shots.current); }
  }, [onDone]);

  // Check a frame about three times a second until the pose of this step is right.
  useEffect(() => {
    if (!camera.active) return;
    let stop = false;
    const loop = async () => {
      while (!stop && alive.current && stepRef.current < STEPS.length) {
        const v = video.current;
        const blob = v ? await frameOf(v, 640) : null;
        if (blob) {
          const form = new FormData(); form.append("image", blob, "f.jpg");
          const c = await api<Check>(`profiles/${profileId}/people/scan-check/`, "POST", form).catch(() => null);
          if (stop) return;
          if (c) {
            if (c.faces === 0) setHint(L("No veo una cara", "I can't see a face"));
            else if (c.faces > 1) setHint(L("Solo una persona frente a la cámara", "Only one person in front of the camera"));
            else if ((c.size ?? 0) < 80) setHint(L("Acércate un poco", "Come a little closer"));
            else if (!c.sharp) setHint(L("Quédate quieto un momento", "Hold still for a moment"));
            else if (STEPS[stepRef.current].ok(c, baseline.current)) { await finishStep(c); continue; }
            else setHint("");
          }
        }
        await new Promise((r) => setTimeout(r, 300));
      }
    };
    void loop();
    return () => { stop = true; };
  }, [camera.active, finishStep, profileId]);

  const skip = () => { if (step > 0) void finishStep({ faces: 1, yaw: 0, pitch: baseline.current.pitch }); };
  const current = STEPS[Math.min(step, STEPS.length - 1)];
  return (
    <div className="scanner">
      <h2>{L(`Escaneando a ${who}`, `Scanning ${who}`)}</h2>
      <div className={`scan-ring${step >= STEPS.length ? " is-done" : ""}`}>
        <video ref={(el) => { video.current = el; camera.bind(el); }} className={camera.mirrored ? "is-mirror" : ""} muted playsInline aria-hidden="true" />
        <span className="scan-oval" />
      </div>
      <div className="scan-dots" aria-hidden="true">{STEPS.map((_, i) => <i key={i} className={i < step ? "done" : i === step ? "now" : ""} />)}</div>
      <p className="scan-step" role="status" aria-live="polite">{step < STEPS.length ? (es ? current.es : current.en) : L("Listo", "Done")}</p>
      <p className="scan-hint">{cameraError || hint}</p>
      <div className="actions">
        {stalled && step > 0 && step < STEPS.length && <button type="button" className="btn btn-outline btn-sm btn-pill" onClick={skip}>{L("Saltar este paso", "Skip this step")}</button>}
        {camera.canSwitch && <button type="button" className="btn btn-outline btn-sm btn-pill" onClick={() => void camera.switchCamera()}>{L("Cambiar cámara", "Switch camera")}</button>}
        <button type="button" className="text-btn" onClick={onCancel}>{L("Cancelar", "Cancel")}</button>
      </div>
    </div>
  );
}

/** Live check: names over the faces the camera sees. */
function Tester({ profileId, locale, onClose }: { profileId: string; locale: string; onClose: () => void }) {
  const es = locale === "es-EC";
  const L = (a: string, b: string) => (es ? a : b);
  const camera = useCamera();
  const video = useRef<HTMLVideoElement | null>(null);
  const [found, setFound] = useState<Found[]>([]);
  useEffect(() => { void camera.start("user"); return () => camera.stop(); }, []);
  useEffect(() => {
    if (!camera.active) return;
    let stop = false;
    const loop = async () => {
      while (!stop) {
        const blob = video.current ? await frameOf(video.current, 960) : null;
        if (blob) {
          const form = new FormData(); form.append("image", blob, "f.jpg");
          const r = await api<{ faces: Found[] }>(`profiles/${profileId}/people/identify/`, "POST", form).catch(() => null);
          if (!stop && r) setFound(r.faces);
        }
        await new Promise((res) => setTimeout(res, 700));
      }
    };
    void loop();
    return () => { stop = true; };
  }, [camera.active, profileId]);
  const mirrored = camera.mirrored;
  return (
    <div className="scanner">
      <div className="test-frame">
        <video ref={(el) => { video.current = el; camera.bind(el); }} className={mirrored ? "is-mirror" : ""} muted playsInline aria-hidden="true" />
        {found.map((f, i) => {
          const [x1, y1, x2, y2] = f.box;
          const left = mirrored ? 1 - x2 : x1;
          return (
            <span key={i} className={`face-box${f.person ? " is-known" : ""}`} style={{ left: `${left * 100}%`, top: `${y1 * 100}%`, width: `${(x2 - x1) * 100}%`, height: `${(y2 - y1) * 100}%` }}>
              <em>{f.person ? (f.person.is_self ? L("Tú", "You") : f.person.display_name) : "?"}</em>
            </span>
          );
        })}
      </div>
      <p className="scan-step" aria-live="polite">{found.filter((f) => f.person).map((f) => f.person!.is_self ? L("Tú", "You") : f.person!.display_name).join(", ") || L("Buscando caras conocidas…", "Looking for known faces…")}</p>
      <div className="actions"><button type="button" className="btn btn-outline btn-pill" onClick={onClose}>{L("Cerrar", "Close")}</button></div>
    </div>
  );
}

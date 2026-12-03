import { useEffect, useRef, useState } from "react";
import { api, APIError } from "../api";
import type { WithProfile } from "../ui";
import type { Located, Scene } from "../types";
import { useCamera } from "../components/aingel/useCamera";
import { useScreen } from "../components/aingel/useScreen";
import { useAingelVoice } from "../components/aingel/useOutputAudioLevel";

type Mode = "describe" | "drawing" | "find";
type Source = "upload" | "camera" | "screen";
type Formal = { aspect: string; observation: string; hypothesis: string };
type Content = { element: string; observation: string; hypothesis: string };
type Drawing = {
  mode: string; test: string; summary: string; formal: Formal[]; content: Content[];
  integration: string; interview: string[]; limits: string[]; latency_ms?: number;
};

const TESTS_ES: [string, string][] = [["auto", "Detectar"], ["htp", "Casa-Árbol-Persona (HTP)"], ["human_figure", "Figura humana"], ["tree", "Test del árbol"], ["family", "Dibujo de la familia"], ["rain", "Persona bajo la lluvia"], ["free", "Dibujo libre"]];
const TESTS_EN: [string, string][] = [["auto", "Detect"], ["htp", "House-Tree-Person (HTP)"], ["human_figure", "Human figure"], ["tree", "Tree test"], ["family", "Family drawing"], ["rain", "Person in the rain"], ["free", "Free drawing"]];

/** Ver: describe a photo, the camera or the screen; interpret a drawing (psychology practice); find an object. */
export default function See({ profile, locale }: WithProfile) {
  const es = locale === "es-EC";
  const L = (a: string, b: string) => (es ? a : b);
  const camera = useCamera();
  const screen = useScreen();
  const voice = useAingelVoice(profile.id, profile.locale);
  const [mode, setMode] = useState<Mode>("describe");
  const [image, setImage] = useState<Blob | null>(null);
  const [source, setSource] = useState<Source>("upload");
  const [preview, setPreview] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [scene, setScene] = useState<Scene | null>(null);
  const [drawing, setDrawing] = useState<Drawing | null>(null);
  const [located, setLocated] = useState<Located | null>(null);
  // A drawing is described stroke by stroke by default; the psychology-practice interpretation is opt-in.
  const [reading, setReading] = useState<"strokes" | "interpret">("strokes");
  const [strokes, setStrokes] = useState("");
  const [test, setTest] = useState("auto");
  const [context, setContext] = useState("");
  const [objectName, setObjectName] = useState("");
  const fileInput = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!image) { setPreview(""); return; }
    const url = URL.createObjectURL(image);
    setPreview(url);
    return () => URL.revokeObjectURL(url);
  }, [image]);
  useEffect(() => { setScene(null); setDrawing(null); setStrokes(""); setLocated(null); setError(""); voice.stop(); }, [image, mode, reading]);

  const take = (blob: Blob | null, from: Source) => { if (blob) { setImage(blob); setSource(from); } };
  const fromScreen = async () => {
    const r = await screen.start();
    if (r !== true) { setError(r === "denied" ? L("No se compartió la pantalla.", "The screen wasn't shared.") : L("Este navegador no puede compartir la pantalla.", "This browser can't share the screen.")); return; }
    await new Promise((res) => setTimeout(res, 400));
    take(await screen.capture(2000, 0.9), "screen");
    screen.stop();
  };
  const openCamera = async () => {
    setError("");
    const r = await camera.start();
    if (r !== true && r) setError(r === "denied" ? L("Permite la cámara en el navegador.", "Allow the camera in your browser.") : L("No encontré una cámara.", "No camera found."));
  };
  const shoot = async () => { take(await camera.capture(2000, 0.92), "camera"); camera.stop(); };

  const form = () => {
    const f = new FormData();
    f.append("image", image!, "image.jpg");
    f.append("locale", profile.locale);
    f.append("profile", profile.id);
    return f;
  };
  const go = async () => {
    if (!image) return;
    setBusy(true); setError(""); voice.stop();
    try {
      if (mode === "describe") {
        const f = form();
        f.append("kind", source === "screen" ? "screen" : "scene");
        if (source !== "screen") f.append("family", "true");
        const r = await api<Scene>("scene/", "POST", f);
        setScene(r);
        voice.speak([r.people_line, r.text].filter(Boolean).join(" "));
      } else if (mode === "drawing" && reading === "strokes") {
        const f = form();
        f.append("kind", "drawing");
        const r = await api<Scene>("scene/", "POST", f);
        setStrokes(r.text);
        voice.speak(r.text);
      } else if (mode === "drawing") {
        const f = form();
        f.append("test", test);
        if (context.trim()) f.append("context", context.trim());
        const r = await api<Drawing>("drawing/", "POST", f);
        setDrawing(r);
        if (r.summary) voice.speak(r.summary);
      } else {
        const f = form();
        f.append("object_name", objectName.trim());
        const r = await api<Located>("locate/", "POST", f);
        setLocated(r);
        const n = r.matches.length;
        voice.speak(n ? L(`Encontré ${n}.`, `I found ${n}.`) : L(`No encontré ${objectName.trim()}.`, `I didn't find ${objectName.trim()}.`));
      }
    } catch (e) {
      const status = e instanceof APIError ? e.status : 0;
      setError(status === 429 ? L("Espera un minuto y vuelve a intentar.", "Wait a minute and try again.") : L("No pude analizar la imagen. Inténtalo otra vez.", "I couldn't analyse the image. Try again."));
    } finally { setBusy(false); }
  };

  const MODES: [Mode, string][] = [["describe", L("Describir", "Describe")], ["drawing", L("Dibujo", "Drawing")], ["find", L("Buscar objeto", "Find object")]];
  const action = mode === "describe" || (mode === "drawing" && reading === "strokes") ? L("Describir", "Describe") : mode === "drawing" ? L("Interpretar", "Interpret") : L("Buscar", "Find");
  const ready = !!image && !busy && (mode !== "find" || !!objectName.trim());

  return (
    <>
      <section className="panel see">
        <div className="seg seg--wide" role="tablist" aria-label={L("Qué hacer", "What to do")}>
          {MODES.map(([m, label]) => <button key={m} type="button" role="tab" aria-selected={mode === m} className={mode === m ? "is-on" : ""} onClick={() => setMode(m)}>{label}</button>)}
        </div>

        <div className="see-sources">
          <button type="button" className="btn btn-outline btn-pill" onClick={() => fileInput.current?.click()}>{L("Subir foto", "Upload photo")}</button>
          <input ref={fileInput} type="file" accept="image/*" hidden onChange={(e) => { take(e.target.files?.[0] ?? null, "upload"); e.target.value = ""; }} />
          <button type="button" className="btn btn-outline btn-pill" onClick={() => void (camera.active ? shoot() : openCamera())}>{camera.active ? L("Tomar la foto", "Take the photo") : L("Usar la cámara", "Use the camera")}</button>
          {screen.supported && <button type="button" className="btn btn-outline btn-pill" onClick={() => void fromScreen()}>{L("Mi pantalla", "My screen")}</button>}
        </div>

        <div className="see-stage">
          {camera.active
            ? <video ref={camera.bind} className={camera.mirrored ? "is-mirror" : ""} muted playsInline />
            : preview
              ? (
                <div className="vision-stage">
                  <img src={preview} alt={L("Imagen elegida", "Chosen image")} />
                  {located?.matches.map((m) => (
                    <div key={m.id} className="object-overlay" style={{ insetInlineStart: `${m.box[0] * 100}%`, top: `${m.box[1] * 100}%`, width: `${(m.box[2] - m.box[0]) * 100}%`, height: `${(m.box[3] - m.box[1]) * 100}%` }}>
                      <span>{(m as { label?: string }).label || objectName}</span>
                    </div>
                  ))}
                </div>
              )
              : <p className="muted">{mode === "drawing" ? L("Sube o fotografía el dibujo, completo y con buena luz.", "Upload or photograph the whole drawing in good light.") : L("Sube una foto, usa la cámara o comparte tu pantalla.", "Upload a photo, use the camera or share your screen.")}</p>}
        </div>

        {mode === "drawing" && (
          <div className="seg" role="group" aria-label={L("Cómo leer el dibujo", "How to read the drawing")}>
            <button type="button" aria-pressed={reading === "strokes"} className={reading === "strokes" ? "is-on" : ""} onClick={() => setReading("strokes")}>{L("Trazos", "Strokes")}</button>
            <button type="button" aria-pressed={reading === "interpret"} className={reading === "interpret" ? "is-on" : ""} onClick={() => setReading("interpret")}>{L("Interpretación", "Interpretation")}</button>
          </div>
        )}
        {mode === "drawing" && reading === "interpret" && (
          <div className="see-options">
            <label className="input-field"><span>{L("Prueba", "Test")}</span>
              <select value={test} onChange={(e) => setTest(e.target.value)}>{(es ? TESTS_ES : TESTS_EN).map(([v, label]) => <option key={v} value={v}>{label}</option>)}</select>
            </label>
            <label className="input-field"><span>{L("Datos (opcional)", "Details (optional)")}</span>
              <input value={context} onChange={(e) => setContext(e.target.value)} maxLength={400} placeholder={L("Edad, sexo, consigna…", "Age, sex, instructions…")} />
            </label>
          </div>
        )}
        {mode === "find" && (
          <label className="input-field"><span>{L("Objeto", "Object")}</span>
            <input value={objectName} onChange={(e) => setObjectName(e.target.value)} maxLength={80} placeholder={L("llaves, gafas, taza…", "keys, glasses, cup…")} />
          </label>
        )}

        <div className="actions">
          <button type="button" className="btn btn-primary btn-pill" disabled={!ready} onClick={() => void go()}>{busy ? L("Analizando…", "Analysing…") : action}</button>
          {voice.speaking && <button type="button" className="btn btn-outline btn-pill" onClick={() => voice.stop()}>{L("Detener lectura", "Stop reading")}</button>}
        </div>
        {error && <p className="error" role="alert">{error}</p>}
      </section>

      {scene && (
        <section className="panel" aria-live="polite">
          <p className="scene-result">{[scene.people_line, scene.text].filter(Boolean).join(" ")}</p>
          <button type="button" className="btn btn-outline btn-sm btn-pill" onClick={() => voice.speak([scene.people_line, scene.text].filter(Boolean).join(" "))}>{L("Leer", "Read")}</button>
        </section>
      )}

      {strokes && (
        <section className="panel" aria-live="polite">
          <p className="scene-result">{strokes}</p>
          <button type="button" className="btn btn-outline btn-sm btn-pill" onClick={() => voice.speak(strokes)}>{L("Leer", "Read")}</button>
        </section>
      )}

      {located && (
        <section className="panel" aria-live="polite">
          <p>{located.matches.length ? located.matches.map((m) => ({ left: L("a la izquierda", "on the left"), right: L("a la derecha", "on the right"), center: L("al centro", "in the centre") })[m.horizontal]).join(", ") : L("No lo encontré en esta imagen.", "Not found in this image.")}</p>
        </section>
      )}

      {drawing && (
        <section className="panel drawing" aria-live="polite">
          {drawing.test && <span className="badge">{drawing.test}</span>}
          <p className="drawing-summary">{drawing.summary}</p>
          <button type="button" className="btn btn-outline btn-sm btn-pill" onClick={() => voice.speak(drawing.summary)}>{L("Leer resumen", "Read summary")}</button>
          {drawing.formal.length > 0 && (
            <>
              <h2>{L("Aspectos formales", "Formal aspects")}</h2>
              <dl className="drawing-list">{drawing.formal.map((x, i) => (
                <div key={i}><dt>{x.aspect}</dt><dd><span>{x.observation}</span><em>{x.hypothesis}</em></dd></div>
              ))}</dl>
            </>
          )}
          {drawing.content.length > 0 && (
            <>
              <h2>{L("Contenido", "Content")}</h2>
              <dl className="drawing-list">{drawing.content.map((x, i) => (
                <div key={i}><dt>{x.element}</dt><dd><span>{x.observation}</span><em>{x.hypothesis}</em></dd></div>
              ))}</dl>
            </>
          )}
          {drawing.integration && <><h2>{L("Integración", "Integration")}</h2><p>{drawing.integration}</p></>}
          {drawing.interview.length > 0 && <><h2>{L("Preguntas para la entrevista", "Interview questions")}</h2><ul>{drawing.interview.map((q, i) => <li key={i}>{q}</li>)}</ul></>}
          {drawing.limits.length > 0 && <><h2>{L("Lo que la foto no muestra", "What the photo can't show")}</h2><ul className="muted">{drawing.limits.map((q, i) => <li key={i}>{q}</li>)}</ul></>}
        </section>
      )}
    </>
  );
}

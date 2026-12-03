import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import type { Profile } from "../types";

const PAIR_KEY = "aingel-pair";
export const DOWNLOAD = "/downloads/AINGEL-Setup.exe";

/** `?conectar=CODE` comes from AINGEL for Windows; it is kept through sign-in. */
export function pendingPairCode(): string {
  const code = new URLSearchParams(location.search).get("conectar");
  if (code && /^[A-Za-z0-9]{4,12}$/.test(code)) {
    sessionStorage.setItem(PAIR_KEY, code.toUpperCase());
    const url = new URL(location.href);
    url.searchParams.delete("conectar");
    history.replaceState(null, "", url.pathname + url.search + url.hash);
  }
  return sessionStorage.getItem(PAIR_KEY) || "";
}

export function PairDialog({ profile, code, onClose }: { profile: Profile; code: string; onClose: () => void }) {
  const es = profile.locale.toLowerCase().startsWith("es");
  const L = (a: string, b: string) => (es ? a : b);
  const ref = useRef<HTMLDialogElement>(null);
  const [pc, setPc] = useState("");
  const [state, setState] = useState<"ask" | "busy" | "done" | "expired" | "error">("ask");

  useEffect(() => {
    ref.current?.showModal();
    api<{ name: string }>(`agent/pair/approve/?code=${encodeURIComponent(code)}`)
      .then((r) => setPc(r.name))
      .catch(() => { sessionStorage.removeItem(PAIR_KEY); setState("expired"); });
  }, [code]);

  const connect = async () => {
    setState("busy");
    try {
      await api("agent/pair/approve/", "POST", { code, profile: profile.id });
      sessionStorage.removeItem(PAIR_KEY);
      setState("done");
    } catch { setState("error"); }
  };
  const close = () => { sessionStorage.removeItem(PAIR_KEY); ref.current?.close(); };

  return (
    <dialog ref={ref} className="support-dialog" onClose={() => { sessionStorage.removeItem(PAIR_KEY); onClose(); }} aria-labelledby="pair-title">
      <h2 id="pair-title">{L("AINGEL en tu PC", "AINGEL on your PC")}</h2>
      <p className="support-text" aria-live="polite">
        {state === "done" ? L(`Listo. AINGEL ya está en «${pc}».`, `Done. AINGEL is on «${pc}».`)
          : state === "expired" ? L("Este código ya venció. Abre AINGEL otra vez en la computadora.", "This code expired. Open AINGEL again on the computer.")
          : state === "error" ? L("No pude conectar la computadora. Intenta otra vez.", "I couldn't connect the computer. Try again.")
          : L(`¿Conectar «${pc || "…"}» con la cuenta de ${profile.display_name}?`, `Connect «${pc || "…"}» to ${profile.display_name}'s account?`)}
      </p>
      <p className="hint">{L(`Código ${code}`, `Code ${code}`)}</p>
      <div className="actions">
        {(state === "ask" || state === "busy" || state === "error") && pc
          ? <>
            <button type="button" className="btn btn-outline btn-pill" onClick={close}>{L("Cancelar", "Cancel")}</button>
            <button type="button" className="btn btn-primary btn-pill" autoFocus disabled={state === "busy"} onClick={() => void connect()}>{L("Conectar", "Connect")}</button>
          </>
          : <button type="button" className="btn btn-primary btn-pill" autoFocus onClick={close}>{L("Cerrar", "Close")}</button>}
      </div>
    </dialog>
  );
}

/** Settings: download AINGEL for Windows. */
export function PcAgentPanel({ profile }: { profile: Profile }) {
  const es = profile.locale.toLowerCase().startsWith("es");
  const L = (a: string, b: string) => (es ? a : b);
  return (
    <section className="panel">
      <h2>{L("AINGEL en tu PC", "AINGEL on your PC")}</h2>
      <p className="hint">{L("Controla la computadora con la voz: abre programas, lee la pantalla, escribe, pone videos. Presiona Alt + Shift + A para hablarle.",
        "Control the computer by voice: open programs, read the screen, type, play videos. Press Alt + Shift + A to talk.")}</p>
      <a className="btn btn-primary btn-pill" href={DOWNLOAD} download>{L("Descargar para Windows", "Download for Windows")}</a>
    </section>
  );
}

/** The extension installed by AINGEL for Windows connects itself to the signed-in profile the first time AINGEL opens. */
export function useExtensionAutoConnect(profile: Profile | undefined) {
  useEffect(() => {
    if (!profile) return;
    let sent = false;
    const onMessage = async (event: MessageEvent) => {
      if (event.source !== window || event.origin !== location.origin) return;
      const data = event.data;
      if (!data || data.source !== "aingel-extension" || data.type !== "ready" || !data.needsToken || sent) return;
      sent = true;
      try {
        const r = await api<{ token: string }>("auth/extension-token/", "POST", { profile: profile.id });
        window.postMessage({ source: "aingel-page", type: "token", token: r.token }, location.origin);
      } catch { sent = false; }
    };
    window.addEventListener("message", onMessage);
    window.postMessage({ source: "aingel-page", type: "ping" }, location.origin);
    return () => window.removeEventListener("message", onMessage);
  }, [profile?.id]);
}

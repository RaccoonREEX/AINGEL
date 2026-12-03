import { useState } from "react";
import { api } from "../api";
import type { Profile } from "../types";

/** Creates the code that connects the AINGEL browser extension to this profile. */
export default function ExtensionConnect({ profile }: { profile: Profile }) {
  const es = profile.locale.toLowerCase().startsWith("es");
  const L = (a: string, b: string) => (es ? a : b);
  const [token, setToken] = useState("");
  const [state, setState] = useState<"" | "busy" | "copied" | "error">("");
  const create = async () => {
    setState("busy");
    try {
      const r = await api<{ token: string }>("auth/extension-token/", "POST", { profile: profile.id });
      setToken(r.token); setState("");
    } catch { setState("error"); }
  };
  const copy = async () => {
    try { await navigator.clipboard.writeText(token); setState("copied"); } catch { setState("error"); }
  };
  return (
    <section className="panel">
      <h2>{L("Extensión del navegador", "Browser extension")}</h2>
      <p className="hint">{L("AINGEL aparece sobre YouTube y otras páginas y traduce a señas lo que se dice.", "AINGEL appears over YouTube and other pages and signs what is said.")}</p>
      {!token
        ? <button type="button" className="btn btn-outline btn-pill" disabled={state === "busy"} onClick={() => void create()}>{L("Crear código", "Create code")}</button>
        : (
          <div className="ext-token">
            <textarea readOnly value={token} rows={3} onFocus={(e) => e.target.select()} aria-label={L("Código de la extensión", "Extension code")} />
            <button type="button" className="btn btn-primary btn-pill" onClick={() => void copy()}>{state === "copied" ? L("Copiado", "Copied") : L("Copiar", "Copy")}</button>
            <p className="hint">{L("Pégalo en la extensión, en Conexión.", "Paste it in the extension, under Connection.")}</p>
          </div>
        )}
      {state === "error" && <p className="error" role="alert">{L("No pude crear el código.", "I couldn't create the code.")}</p>}
    </section>
  );
}

import { useCallback, useEffect, useRef, useState } from "react";

/**
 * The AINGEL browser extension, seen from the web app: it opens sites, plays videos, pauses, reads and presses links
 * in the browser when the person asks by voice. Without the extension, `available` stays false.
 */
export type BrowserCommand =
  | { kind: "open"; url: string }
  | { kind: "play"; query: string }
  | { kind: "media"; command: string }
  | { kind: "read" }
  | { kind: "click"; target: string; confirmed?: boolean }
  | { kind: "navigate"; command: string }
  | { kind: "status" };
export type BrowserResult = {
  ok: boolean; error?: string; title?: string; label?: string; needsConfirm?: string;
  page?: { title: string; url: string; text: string };
};

export function useBrowserControl(onListen?: () => void) {
  const [available, setAvailable] = useState(false);
  const pending = useRef(new Map<string, (r: BrowserResult) => void>());
  const listen = useRef(onListen); listen.current = onListen;

  useEffect(() => {
    const onMessage = (event: MessageEvent) => {
      if (event.source !== window || event.origin !== location.origin) return;
      const data = event.data;
      if (!data || data.source !== "aingel-extension") return;
      if (data.type === "ready") setAvailable(true);
      if (data.type === "listen") listen.current?.();
      if (data.type === "result" && typeof data.id === "string") {
        pending.current.get(data.id)?.(data.result as BrowserResult);
        pending.current.delete(data.id);
      }
    };
    window.addEventListener("message", onMessage);
    window.postMessage({ source: "aingel-page", type: "ping" }, location.origin);
    return () => window.removeEventListener("message", onMessage);
  }, []);

  const run = useCallback((command: BrowserCommand, timeout = 40000) => new Promise<BrowserResult>((resolve) => {
    const id = Math.random().toString(36).slice(2);
    const timer = window.setTimeout(() => { pending.current.delete(id); resolve({ ok: false, error: "timeout" }); }, timeout);
    pending.current.set(id, (r) => { clearTimeout(timer); resolve(r); });
    window.postMessage({ source: "aingel-page", type: "browser", id, command }, location.origin);
  }), []);

  return { available, run };
}

/** Well-known sites by the names people say; anything else that looks like an address opens as is, the rest is searched. */
const SITES: [RegExp, string, string][] = [
  [/^you ?tube$/, "https://www.youtube.com/", "YouTube"],
  [/^(gmail|correo( de google)?|mi correo)$/, "https://mail.google.com/", "Gmail"],
  [/^(outlook|hotmail)$/, "https://outlook.live.com/mail/", "Outlook"],
  [/^google$/, "https://www.google.com/", "Google"],
  [/^(google )?(maps|mapas)$/, "https://www.google.com/maps", "Google Maps"],
  [/^(google )?(noticias|news)$/, "https://news.google.com/?hl=es-419&gl=EC&ceid=EC:es-419", "Google Noticias"],
  [/^facebook$/, "https://www.facebook.com/", "Facebook"],
  [/^instagram$/, "https://www.instagram.com/", "Instagram"],
  [/^(whatsapp|whatsapp web|wasap)$/, "https://web.whatsapp.com/", "WhatsApp Web"],
  [/^(twitter|x)$/, "https://x.com/", "X"],
  [/^tik ?tok$/, "https://www.tiktok.com/", "TikTok"],
  [/^netflix$/, "https://www.netflix.com/", "Netflix"],
  [/^spotify$/, "https://open.spotify.com/", "Spotify"],
  [/^(wikipedia|wiki)$/, "https://es.wikipedia.org/", "Wikipedia"],
  [/^amazon$/, "https://www.amazon.com/", "Amazon"],
  [/^mercado ?libre$/, "https://www.mercadolibre.com.ec/", "Mercado Libre"],
  [/^linkedin$/, "https://www.linkedin.com/", "LinkedIn"],
  [/^el universo$/, "https://www.eluniverso.com/", "El Universo"],
  [/^el comercio$/, "https://www.elcomercio.com/", "El Comercio"],
  [/^primicias$/, "https://www.primicias.ec/", "Primicias"],
  [/^(el )?iess$/, "https://www.iess.gob.ec/", "IESS"],
  [/^(el )?sri$/, "https://www.sri.gob.ec/", "SRI"],
];

export function siteUrl(spoken: string): { url: string; name: string } {
  const s = spoken.toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, "").replace(/^(la |el )?(pagina|sitio|web)( de| del)? /, "").replace(/[.!?¿¡]+$/, "").trim();
  for (const [re, url, name] of SITES) if (re.test(s)) return { url, name };
  if (/^(https?:\/\/)?[a-z0-9-]+(\.[a-z0-9-]+)+(\/\S*)?$/.test(s.replace(/\s+/g, ""))) {
    const host = s.replace(/\s+/g, "");
    return { url: /^https?:\/\//.test(host) ? host : "https://" + host, name: host.replace(/^https?:\/\//, "").replace(/\/$/, "") };
  }
  return { url: "https://www.google.com/search?q=" + encodeURIComponent(spoken), name: spoken };
}

export const searchUrl = (query: string, where: string) =>
  where === "youtube" ? "https://www.youtube.com/results?search_query=" + encodeURIComponent(query) : "https://www.google.com/search?q=" + encodeURIComponent(query);

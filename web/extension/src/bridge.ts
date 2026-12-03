/*
 * Runs only on the AINGEL web app. Lets the app ask the extension to act in the browser (open a site, play a video,
 * pause, read the page…) and lets the Alt+Shift+A shortcut make AINGEL listen from any tab.
 * Page → extension: window.postMessage({ source: "aingel-page", id, type: "browser", command })
 * Extension → page: { source: "aingel-extension", type: "ready" | "result" | "listen", id?, result?, needsToken? }
 * When the extension is not connected to this AINGEL yet (installed by AINGEL for Windows), the signed-in app sends
 * { source: "aingel-page", type: "token", token } and the extension keeps it with this server.
 */
import { loadSettings, saveSettings } from "./shared";

const post = (data: Record<string, unknown>) => window.postMessage({ source: "aingel-extension", ...data }, location.origin);

window.addEventListener("message", (event) => {
  if (event.source !== window || event.origin !== location.origin) return;
  const data = event.data;
  if (!data || data.source !== "aingel-page") return;
  if (data.type === "ping") { void ready(); return; }
  if (data.type === "token" && typeof data.token === "string" && /^aingel\.[\w.:-]{20,4000}$/.test(data.token)) {
    void saveSettings({ token: data.token, server: location.origin }).then(() => post({ type: "connected" }));
    return;
  }
  if (data.type === "browser" && typeof data.id === "string" && data.command && typeof data.command.kind === "string") {
    chrome.runtime.sendMessage({ type: "browser", command: data.command })
      .then((result) => post({ type: "result", id: data.id, result }))
      .catch(() => post({ type: "result", id: data.id, result: { ok: false, error: "extension_unavailable" } }));
  }
});

chrome.runtime.onMessage.addListener((msg) => {
  if (msg?.type === "listen") post({ type: "listen" });
  return false;
});

// Tell the extension which tab is AINGEL, and the page that the extension is here.
chrome.runtime.sendMessage({ type: "aingel-here" }).catch(() => {});
async function ready() {
  const s = await loadSettings();
  const needsToken = !s.token || s.server.replace(/\/+$/, "") !== location.origin;
  post({ type: "ready", version: chrome.runtime.getManifest().version, needsToken });
}
void ready();

import { loadSettings, saveSettings } from "./shared";

const $ = <T extends HTMLElement>(id: string) => document.getElementById(id) as T;
const msg = (text: string, error = false) => { const m = $("msg"); m.textContent = text; m.className = error ? "msg err" : "msg"; };

async function activeTab() {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  return tab;
}

async function hello() {
  const r = await chrome.runtime.sendMessage({ type: "hello" });
  if (r?.ok) {
    $("who").textContent = `Conectada · ${r.name}`;
    await saveSettings({ locale: r.locale, name: r.name });
    return true;
  }
  $("who").textContent = "Sin conectar: señas con la regla local";
  ($("connect") as HTMLDetailsElement).open = true;
  return false;
}

async function main() {
  const s = await loadSettings();
  ($("server") as HTMLInputElement).value = s.server;
  ($("token") as HTMLTextAreaElement).value = s.token;
  ($("youtube") as HTMLInputElement).checked = s.youtube;
  ($("pause") as HTMLInputElement).checked = s.pauseWhenBehind;
  if (s.token) void hello(); else { $("who").textContent = "Conecta tu cuenta para traducir por sentido"; ($("connect") as HTMLDetailsElement).open = true; }

  const tab = await activeTab();
  const listen = $("listen") as HTMLButtonElement;
  const state = tab?.id ? await chrome.runtime.sendMessage({ type: "capture-state", tabId: tab.id }) : null;
  const paint = (on: boolean) => { listen.textContent = on ? "Dejar de escuchar la pestaña" : "Traducir el audio de esta pestaña"; listen.className = on ? "on" : "ghost"; };
  paint(!!state?.on);

  $("youtube").addEventListener("change", (e) => void saveSettings({ youtube: (e.target as HTMLInputElement).checked }));
  $("pause").addEventListener("change", (e) => void saveSettings({ pauseWhenBehind: (e.target as HTMLInputElement).checked }));

  $("save").addEventListener("click", async () => {
    const server = ($("server") as HTMLInputElement).value.trim().replace(/\/+$/, "") || "http://127.0.0.1:5173";
    const token = ($("token") as HTMLTextAreaElement).value.trim();
    await saveSettings({ server, token });
    msg(await hello() ? "Listo." : "No pude conectar. Revisa la dirección y el código.", false);
  });

  const inject = async () => {
    if (!tab?.id) return false;
    try {
      await chrome.scripting.executeScript({ target: { tabId: tab.id }, files: ["content.js"] });
      return true;
    } catch {
      msg("Esta página no permite extensiones.", true);
      return false;
    }
  };

  $("show").addEventListener("click", async () => { if (await inject()) window.close(); });

  listen.addEventListener("click", async () => {
    if (!tab?.id) return;
    if (listen.classList.contains("on")) {
      await chrome.runtime.sendMessage({ type: "capture-stop", tabId: tab.id });
      paint(false);
      return;
    }
    if (!(await inject())) return;
    try {
      const streamId = await new Promise<string>((resolve, reject) =>
        chrome.tabCapture.getMediaStreamId({ targetTabId: tab.id }, (id) => (chrome.runtime.lastError || !id ? reject(chrome.runtime.lastError) : resolve(id))));
      const r = await chrome.runtime.sendMessage({ type: "capture-start", tabId: tab.id, streamId });
      if (!r?.ok) throw new Error(r?.error);
      paint(true);
      msg("Escuchando. AINGEL signa lo que se dice.");
    } catch {
      msg("No pude escuchar esta pestaña.", true);
    }
  });
}

void main();

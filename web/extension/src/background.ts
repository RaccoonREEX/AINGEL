/*
 * Service worker: talks to the AINGEL server with the extension token (no page CORS), and runs tab-audio capture in
 * an offscreen document, forwarding each transcript to the tab's AINGEL overlay.
 */
import { loadSettings, type Message } from "./shared";
import { browserCommand } from "./browser";

const AINGEL_TAB = "aingel-tab";

/** The bridge also runs on the AINGEL server the person configured (beyond localhost, which the manifest covers). */
async function registerBridge() {
  const s = await loadSettings();
  await chrome.scripting.unregisterContentScripts({ ids: ["aingel-bridge"] }).catch(() => {});
  let origin: URL;
  try { origin = new URL(s.server); } catch { return; }
  if (!/^https?:$/.test(origin.protocol) || ["localhost", "127.0.0.1"].includes(origin.hostname)) return;
  await chrome.scripting.registerContentScripts([{ id: "aingel-bridge", matches: [`${origin.protocol}//${origin.hostname}/*`], js: ["bridge.js"], runAt: "document_idle" }]).catch(() => {});
}
chrome.runtime.onInstalled.addListener(() => void registerBridge());
chrome.runtime.onStartup.addListener(() => void registerBridge());
chrome.storage.onChanged.addListener((changes) => { if (changes.server) void registerBridge(); });

/** Alt+Shift+A from any tab: bring AINGEL to the front and make it listen. */
chrome.commands.onCommand.addListener(async (name) => {
  if (name !== "talk") return;
  const id = (await chrome.storage.session.get(AINGEL_TAB))[AINGEL_TAB] as number | undefined;
  const tab = typeof id === "number" ? await chrome.tabs.get(id).catch(() => null) : null;
  if (!tab?.id) { const s = await loadSettings(); await chrome.tabs.create({ url: s.server }); return; }
  await chrome.tabs.update(tab.id, { active: true });
  await chrome.windows.update(tab.windowId, { focused: true }).catch(() => {});
  setTimeout(() => chrome.tabs.sendMessage(tab.id!, { type: "listen" }).catch(() => {}), 250);
});

const capturing = new Map<number, true>();

async function call(path: string, init: RequestInit = {}) {
  const s = await loadSettings();
  if (!s.token) throw new Error("no_token");
  const response = await fetch(s.server.replace(/\/+$/, "") + "/api/v1/" + path, {
    ...init,
    headers: { ...(init.headers || {}), Authorization: "Bearer " + s.token },
  });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(body?.error || "http_" + response.status);
  return body;
}

async function ensureOffscreen() {
  const has = await chrome.offscreen.hasDocument?.();
  if (has) return;
  await chrome.offscreen.createDocument({
    url: "offscreen.html",
    reasons: [chrome.offscreen.Reason.USER_MEDIA],
    justification: "Escuchar el audio de la pestaña para traducirlo a señas",
  });
}

chrome.runtime.onMessage.addListener((msg: Message & { target?: string; tabId?: number }, sender, reply) => {
  if (msg.target === "offscreen") return false;
  if (msg.type === "aingel-here" && sender.tab?.id) { void chrome.storage.session.set({ [AINGEL_TAB]: sender.tab.id }); return false; }
  if (msg.type === "browser" && sender.tab?.id) {
    void chrome.storage.session.set({ [AINGEL_TAB]: sender.tab.id });
    browserCommand(msg.command, sender.tab.id).then(reply).catch(() => reply({ ok: false, error: "failed" }));
    return true;
  }
  if (msg.type === "gloss") {
    call("ext/gloss/", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text: msg.text, vocabulary: msg.vocabulary }) })
      .then((r) => reply({ ok: true, gloss: r.gloss }))
      .catch((e) => reply({ ok: false, error: String(e.message || e) }));
    return true;
  }
  if (msg.type === "hello") {
    call("ext/hello/").then((r) => reply({ ok: true, ...r })).catch((e) => reply({ ok: false, error: String(e.message || e) }));
    return true;
  }
  if (msg.type === "capture-start") {
    (async () => {
      const s = await loadSettings();
      await ensureOffscreen();
      capturing.set(msg.tabId, true);
      await chrome.runtime.sendMessage({ target: "offscreen", type: "start", streamId: msg.streamId, tabId: msg.tabId, server: s.server, token: s.token });
      chrome.tabs.sendMessage(msg.tabId, { type: "status", text: "listening" }).catch(() => {});
      reply({ ok: true });
    })().catch((e) => reply({ ok: false, error: String(e.message || e) }));
    return true;
  }
  if (msg.type === "capture-stop") {
    const tabId = msg.tabId;
    chrome.runtime.sendMessage({ target: "offscreen", type: "stop" }).catch(() => {});
    capturing.clear();
    if (tabId) chrome.tabs.sendMessage(tabId, { type: "status", text: "" }).catch(() => {});
    reply({ ok: true });
    return false;
  }
  if (msg.type === "capture-state") { reply({ on: capturing.has(msg.tabId) }); return false; }
  // From the offscreen document: what the tab said.
  if (msg.type === "heard" && typeof msg.tabId === "number") {
    chrome.tabs.sendMessage(msg.tabId, { type: "heard", text: msg.text }).catch(() => {});
    return false;
  }
  if (msg.type === "status" && typeof msg.tabId === "number") {
    chrome.tabs.sendMessage(msg.tabId, { type: "status", text: msg.text }).catch(() => {});
    return false;
  }
  return false;
});

chrome.tabs.onRemoved.addListener((tabId) => {
  if (capturing.has(tabId)) { capturing.delete(tabId); chrome.runtime.sendMessage({ target: "offscreen", type: "stop" }).catch(() => {}); }
});

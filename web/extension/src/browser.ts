/*
 * What AINGEL can do in the browser when the person asks by voice. Runs in the service worker; every page action is
 * a fixed function injected with chrome.scripting (no code ever comes from the AINGEL page or the model).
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
  ok: boolean;
  error?: string;
  title?: string;
  label?: string;
  needsConfirm?: string;
  page?: { title: string; url: string; text: string };
};

const KEY = "aingel-controlled-tab";

/** The tab AINGEL opened last (kept in session storage: the service worker can be stopped at any time). */
async function controlled(): Promise<chrome.tabs.Tab | null> {
  const id = (await chrome.storage.session.get(KEY))[KEY] as number | undefined;
  if (typeof id === "number") {
    try { return await chrome.tabs.get(id); } catch { /* closed */ }
  }
  return null;
}
const remember = (id: number) => chrome.storage.session.set({ [KEY]: id });

/** The page a command is about: the one AINGEL opened, else something playing, else the last page in front. */
async function target(aingelTab?: number): Promise<chrome.tabs.Tab | null> {
  const own = await controlled();
  if (own) return own;
  const audible = (await chrome.tabs.query({ audible: true })).find((t) => t.id !== aingelTab);
  if (audible) return audible;
  const active = (await chrome.tabs.query({ active: true })).filter((t) => t.id !== aingelTab && /^https?:/.test(t.url || ""));
  return active[0] ?? null;
}

/** Resolves when the tab finished loading the page it is navigating to (not the one it is leaving). */
function loaded(tabId: number, timeout = 15000) {
  return new Promise<void>((resolve) => {
    let done = false, saw = false;
    const finish = () => { if (!done) { done = true; chrome.tabs.onUpdated.removeListener(listen); clearTimeout(timer); resolve(); } };
    const listen = (id: number, info: chrome.tabs.TabChangeInfo) => {
      if (id !== tabId) return;
      if (info.status === "loading") saw = true;
      if (info.status === "complete" && saw) finish();
    };
    const timer = setTimeout(finish, timeout);
    chrome.tabs.onUpdated.addListener(listen);
    setTimeout(() => chrome.tabs.get(tabId).then((t) => { if (!saw && t.status === "complete") finish(); }).catch(finish), 1500);
  });
}

/** Opens [url] in AINGEL's tab (reused, so the person never piles up tabs), in front. */
async function show(url: string, aingelTab?: number) {
  const own = await controlled();
  let tab: chrome.tabs.Tab;
  if (own?.id) tab = await chrome.tabs.update(own.id, { url, active: true });
  else {
    const anchor = aingelTab ? await chrome.tabs.get(aingelTab).catch(() => null) : null;
    tab = await chrome.tabs.create({ url, active: true, ...(anchor ? { windowId: anchor.windowId, index: anchor.index + 1 } : {}) });
  }
  if (tab.windowId !== undefined) await chrome.windows.update(tab.windowId, { focused: true }).catch(() => {});
  await remember(tab.id!);
  return tab;
}

async function run<T>(tabId: number, func: (...args: any[]) => T | Promise<T>, args: unknown[] = []): Promise<T | null> {
  try {
    const [r] = await chrome.scripting.executeScript({ target: { tabId }, func, args });
    return (r?.result as T) ?? null;
  } catch { return null; }
}

/* ---------- Functions injected into pages (self-contained) ---------- */

function firstVideo(): Promise<{ href: string; title: string } | null> {
  return new Promise((resolve) => {
    const started = Date.now();
    const look = () => {
      // Both YouTube layouts: ytd-video-renderer (older) and yt-lockup-view-model (2025). Ads and Shorts are skipped.
      const root = document.querySelector("ytd-search #contents, ytd-search") || document;
      const links = Array.from(root.querySelectorAll<HTMLAnchorElement>("ytd-video-renderer a#video-title, a.ytLockupMetadataViewModelTitle, yt-lockup-view-model a[href*='/watch?']"))
        .filter((a) => a.href.includes("/watch?") && !a.closest("ytd-ad-slot-renderer, ytd-promoted-video-renderer, ytd-in-feed-ad-layout-renderer, ytd-reel-shelf-renderer, grid-shelf-view-model"))
        .map((a) => ({ href: a.href, title: (a.getAttribute("title") || a.getAttribute("aria-label") || a.textContent || "").trim() }))
        .filter((x) => x.title && !/^\d+:\d+/.test(x.title));
      const single = links.find((x) => !/^mix\b/i.test(x.title) && !/[?&]list=/.test(x.href)) || links.find((x) => !/^mix\b/i.test(x.title)) || links[0];
      if (single) { resolve({ href: single.href, title: single.title.replace(/^mix:\s*/i, "") }); return; }
      if (Date.now() - started > 10000) { resolve(null); return; }
      setTimeout(look, 300);
    };
    look();
  });
}

function playing(): Promise<string> {
  return new Promise((resolve) => {
    const started = Date.now();
    const look = () => {
      const v = document.querySelector("video");
      if (v && !v.paused && v.currentTime > 0) { resolve((document.title || "").replace(/ - YouTube$/, "")); return; }
      if (v && v.paused && Date.now() - started > 3000) v.play().catch(() => {});
      if (Date.now() - started > 12000) { resolve((document.title || "").replace(/ - YouTube$/, "")); return; }
      setTimeout(look, 400);
    };
    look();
  });
}

function media(command: string): string {
  const v = Array.from(document.querySelectorAll<HTMLMediaElement>("video, audio")).sort((a, b) => (b.duration || 0) - (a.duration || 0))[0];
  const click = (selector: string) => { const b = document.querySelector<HTMLElement>(selector); if (b && b.offsetParent !== null) { b.click(); return true; } return false; };
  if (command === "skip_ad") return click(".ytp-skip-ad-button, .ytp-ad-skip-button, .ytp-ad-skip-button-modern") ? "ok" : "no_ad";
  if (command === "next") return click(".ytp-next-button") ? "ok" : "no_next";
  if (command === "previous") { if (click(".ytp-prev-button")) return "ok"; if (v) { v.currentTime = 0; return "ok"; } return "no_media"; }
  if (!v) return "no_media";
  if (command === "pause") v.pause();
  else if (command === "play") void v.play();
  else if (command === "louder") { v.muted = false; v.volume = Math.min(1, v.volume + 0.2); }
  else if (command === "quieter") v.volume = Math.max(0.05, v.volume - 0.2);
  else if (command === "mute") v.muted = true;
  else if (command === "unmute") v.muted = false;
  else if (command === "forward") v.currentTime = Math.min(v.duration || Infinity, v.currentTime + 10);
  else if (command === "rewind") v.currentTime = Math.max(0, v.currentTime - 10);
  else return "unknown";
  return "ok";
}

function pageText(): { title: string; url: string; text: string } {
  const root = document.querySelector("article, main, [role=main]") as HTMLElement | null;
  const raw = (root && root.innerText.trim().length > 400 ? root.innerText : document.body.innerText) || "";
  return { title: document.title, url: location.href, text: raw.replace(/[ \t]+/g, " ").replace(/\n{3,}/g, "\n\n").trim().slice(0, 30000) };
}

function press(target: string, confirmed: boolean): { label?: string; needsConfirm?: string; error?: string } {
  const norm = (s: string) => s.toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, "").replace(/\s+/g, " ").trim();
  const want = norm(target);
  const ordinal = /^(el |la )?(primer|primero|primera|first)( (resultado|video|enlace|link|result))?$/.test(want);
  const visible = (el: HTMLElement) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0 && getComputedStyle(el).visibility !== "hidden"; };
  const label = (el: HTMLElement) => (el.getAttribute("aria-label") || el.innerText || (el as HTMLInputElement).value || el.getAttribute("title") || "").trim();
  const all = Array.from(document.querySelectorAll<HTMLElement>("a[href], button, [role=button], [role=link], [role=tab], [role=menuitem], input[type=submit], input[type=button], summary")).filter(visible);
  let found: HTMLElement | undefined;
  if (ordinal) {
    const main = document.querySelector("main, #search, #contents, [role=main]") || document.body;
    found = Array.from(main.querySelectorAll<HTMLElement>("a[href] h3, a#video-title, article a[href], h2 a[href], h3 a[href]")).map((x) => (x.closest("a") as HTMLElement) || x).find(visible);
  } else {
    const scored = all.map((el) => ({ el, text: norm(label(el)) })).filter((x) => x.text && x.text.length < 200);
    found = (scored.find((x) => x.text === want) || scored.find((x) => x.text.startsWith(want)) || scored.find((x) => x.text.includes(want)))?.el;
  }
  if (!found) return { error: "not_found" };
  // Said back to the person: the result's heading, else the first line of the label.
  const heading = found.querySelector("h1, h2, h3, h4") as HTMLElement | null;
  const name = ((heading?.innerText || label(found)).split("\n").map((x) => x.trim()).find(Boolean) || "").slice(0, 120);
  // Anything that sends, buys, pays or deletes waits for a spoken «sí».
  if (!confirmed && /enviar|send|comprar|buy|pagar|pay|eliminar|borrar|delete|remove|confirmar|confirm|publicar|post|transferir|transfer|suscrib|subscribe|aceptar|accept/i.test(norm(name))) return { needsConfirm: name };
  found.focus();
  found.click();
  return { label: name };
}

/* ---------- Commands ---------- */

export async function browserCommand(cmd: BrowserCommand, aingelTab?: number): Promise<BrowserResult> {
  if (cmd.kind === "open") {
    if (!/^https?:\/\//i.test(cmd.url)) return { ok: false, error: "bad_url" };
    const tab = await show(cmd.url, aingelTab);
    await loaded(tab.id!);
    const t = await chrome.tabs.get(tab.id!).catch(() => tab);
    return { ok: true, title: t.title || "" };
  }
  if (cmd.kind === "play") {
    const tab = await show("https://www.youtube.com/results?search_query=" + encodeURIComponent(cmd.query), aingelTab);
    await loaded(tab.id!);
    const first = await run(tab.id!, firstVideo);
    if (!first) return { ok: false, error: "not_found" };
    await chrome.tabs.update(tab.id!, { url: first.href });
    await loaded(tab.id!);
    const title = await run(tab.id!, playing);
    return { ok: true, title: title || first.title };
  }
  const tab = await target(aingelTab);
  if (cmd.kind === "status") return tab?.id ? { ok: true, title: (tab.title || "").slice(0, 200) } : { ok: false, error: "no_page" };
  if (!tab?.id) return { ok: false, error: "no_page" };
  if (cmd.kind === "media") {
    const r = await run(tab.id, media, [cmd.command]);
    return r === "ok" ? { ok: true, title: tab.title } : { ok: false, error: r || "blocked" };
  }
  if (cmd.kind === "read") {
    const page = await run(tab.id, pageText);
    return page?.text ? { ok: true, page } : { ok: false, error: "blocked" };
  }
  if (cmd.kind === "click") {
    const r = await run(tab.id, press, [cmd.target.slice(0, 200), !!cmd.confirmed]);
    if (!r) return { ok: false, error: "blocked" };
    if (r.needsConfirm) return { ok: false, needsConfirm: r.needsConfirm };
    return r.label ? { ok: true, label: r.label } : { ok: false, error: r.error || "not_found" };
  }
  if (cmd.kind === "navigate") {
    if (cmd.command === "close") { await chrome.tabs.remove(tab.id); await chrome.storage.session.remove(KEY); return { ok: true }; }
    if (cmd.command === "back") await chrome.tabs.goBack(tab.id).catch(() => {});
    else if (cmd.command === "forward") await chrome.tabs.goForward(tab.id).catch(() => {});
    else if (cmd.command === "reload") await chrome.tabs.reload(tab.id);
    else return { ok: false, error: "unknown" };
    await loaded(tab.id, 8000);
    const t = await chrome.tabs.get(tab.id).catch(() => tab);
    return { ok: true, title: t.title || "" };
  }
  return { ok: false, error: "unknown" };
}

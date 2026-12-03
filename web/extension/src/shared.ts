/** Settings kept in chrome.storage.local. The token comes from AINGEL web → Personalizar → Extensión. */
export type Settings = {
  server: string;
  token: string;
  /** Show AINGEL by itself on YouTube videos. */
  youtube: boolean;
  /** Pause the video while AINGEL catches up. */
  pauseWhenBehind: boolean;
  locale: string;
  name: string;
  size: number;
};

export const DEFAULTS: Settings = {
  server: "http://127.0.0.1:5173",
  token: "",
  youtube: true,
  pauseWhenBehind: false,
  locale: "es-EC",
  name: "",
  size: 1,
};

/** The server the AINGEL for Windows installer set as browser policy (empty when installed by hand). */
export async function managedServer(): Promise<string> {
  try {
    const managed = await chrome.storage.managed.get("server");
    return typeof managed.server === "string" && /^https?:\/\//.test(managed.server) ? managed.server : "";
  } catch { return ""; }
}

export async function loadSettings(): Promise<Settings> {
  const [stored, server] = await Promise.all([chrome.storage.local.get(Object.keys(DEFAULTS)), managedServer()]);
  return { ...DEFAULTS, ...(server ? { server } : {}), ...stored } as Settings;
}

export const saveSettings = (patch: Partial<Settings>) => chrome.storage.local.set(patch);

export type Message =
  | { type: "browser"; command: import("./browser").BrowserCommand }
  | { type: "aingel-here" }
  | { type: "listen" }
  | { type: "gloss"; text: string; vocabulary: Record<string, string> }
  | { type: "hello" }
  | { type: "capture-start"; tabId: number; streamId: string }
  | { type: "capture-stop"; tabId?: number }
  | { type: "capture-state"; tabId: number }
  | { type: "heard"; text: string }
  | { type: "status"; text: string }
  | { type: "show" }
  | { type: "hide" }
  | { type: "settings-changed" };

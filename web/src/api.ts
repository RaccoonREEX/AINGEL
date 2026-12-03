let csrf = "";

export class APIError extends Error {
  constructor(
    public status: number,
    public detail: unknown,
  ) {
    super("api_error");
  }
}

export async function api<T = unknown>(
  path: string,
  method = "GET",
  data?: unknown,
): Promise<T> {
  const multipart = data instanceof FormData;
  const response = await fetch("/api/v1/" + path, {
    method,
    credentials: "same-origin",
    cache: "no-store",
    headers: {
      ...(method !== "GET" ? { "X-CSRFToken": csrf } : {}),
      ...(!multipart && data !== undefined
        ? { "Content-Type": "application/json" }
        : {}),
    },
    body:
      data === undefined ? undefined : multipart ? data : JSON.stringify(data),
  });
  if (response.status === 204) return undefined as T;
  let body;
  try {
    body = await response.json();
  } catch {
    throw new APIError(response.status, "server_unavailable");
  }
  if (!response.ok) throw new APIError(response.status, body);
  if (body && typeof body.csrf === "string") csrf = body.csrf;
  if (body && typeof body.voice === "boolean") voice.available = body.voice;
  return body as T;
}

/** Set from the session: the server can speak with AINGEL's ElevenLabs voice. */
export const voice = { available: false };

/** AINGEL's voice as an MP3 blob, or null when the server has no voice configured or it failed. */
export async function speechAudio(profileId: string, text: string, signal?: AbortSignal): Promise<Blob | null> {
  if (!voice.available) return null;
  try {
    const response = await fetch(`/api/v1/profiles/${profileId}/voice/`, {
      method: "POST", credentials: "same-origin", cache: "no-store", signal,
      headers: { "X-CSRFToken": csrf, "Content-Type": "application/json" },
      body: JSON.stringify({ text: text.slice(0, 1200) }),
    });
    if (!response.ok || !(response.headers.get("Content-Type") || "").includes("audio")) return null;
    return await response.blob();
  } catch { return null; }
}

/** A recording format this browser can make: webm (Chrome, Firefox), ogg (Firefox) or mp4 (Safari). */
export function recordingType(): string {
  if (typeof MediaRecorder === "undefined") return "";
  return ["audio/webm;codecs=opus", "audio/ogg;codecs=opus", "audio/mp4", "audio/webm"].find((t) => MediaRecorder.isTypeSupported?.(t)) ?? "";
}

/** Speech in a recorded clip → text (Gemini on the server). Empty string when nobody spoke; null on failure. */
export async function transcribe(profileId: string, audio: Blob, previous = ""): Promise<string | null> {
  const form = new FormData();
  const ext = audio.type.includes("ogg") ? "ogg" : audio.type.includes("mp4") ? "m4a" : "webm";
  form.append("audio", new Blob([audio], { type: audio.type.split(";")[0] || "audio/webm" }), `voice.${ext}`);
  form.append("previous", previous.slice(-300));
  try {
    const r = await api<{ text: string }>(`profiles/${profileId}/transcribe/`, "POST", form);
    return (r.text || "").trim();
  } catch { return null; }
}

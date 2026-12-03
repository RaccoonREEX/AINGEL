import { useCallback, useEffect, useRef, useState } from "react";

/**
 * The person's own screen as AINGEL's eyes (getDisplayMedia: the browser asks which screen, window or tab).
 * Same capture API as useCamera. Ends when the person stops sharing from the browser's own bar too.
 */
export function useScreen() {
  const video = useRef<HTMLVideoElement | null>(null);
  const stream = useRef<MediaStream | null>(null);
  const [active, setActive] = useState(false);
  const supported = typeof navigator !== "undefined" && !!navigator.mediaDevices?.getDisplayMedia;

  const stop = useCallback(() => {
    stream.current?.getTracks().forEach((t) => t.stop());
    stream.current = null;
    if (video.current) video.current.srcObject = null;
    setActive(false);
  }, []);

  /** Must run from a tap or click: browsers only share the screen right after a gesture. */
  const start = useCallback(async (): Promise<true | "denied" | "unavailable"> => {
    if (!supported) return "unavailable";
    try {
      const media = await navigator.mediaDevices.getDisplayMedia({ video: { frameRate: 5 }, audio: false });
      stream.current?.getTracks().forEach((t) => t.stop());
      stream.current = media;
      media.getVideoTracks()[0]?.addEventListener("ended", stop);
      const v = video.current ?? (video.current = Object.assign(document.createElement("video"), { muted: true, playsInline: true }));
      v.srcObject = media;
      await v.play().catch(() => {});
      setActive(true);
      return true;
    } catch (e) {
      return e instanceof DOMException && e.name === "NotAllowedError" ? "denied" : "unavailable";
    }
  }, [stop, supported]);

  const capture = useCallback(async (max = 1600, quality = 0.88): Promise<Blob | null> => {
    const v = video.current;
    if (!v || !v.videoWidth) return null;
    const scale = Math.min(1, max / Math.max(v.videoWidth, v.videoHeight));
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(v.videoWidth * scale); canvas.height = Math.round(v.videoHeight * scale);
    canvas.getContext("2d")!.drawImage(v, 0, 0, canvas.width, canvas.height);
    return new Promise((resolve) => canvas.toBlob((b) => resolve(b), "image/jpeg", quality));
  }, []);

  const thumbnail = useCallback((): Uint8ClampedArray | null => {
    const v = video.current;
    if (!v || !v.videoWidth) return null;
    const canvas = document.createElement("canvas");
    canvas.width = 32; canvas.height = 24;
    const ctx = canvas.getContext("2d", { willReadFrequently: true })!;
    ctx.drawImage(v, 0, 0, 32, 24);
    const rgba = ctx.getImageData(0, 0, 32, 24).data, grey = new Uint8ClampedArray(32 * 24);
    for (let i = 0; i < grey.length; i++) grey[i] = (rgba[i * 4] * 3 + rgba[i * 4 + 1] * 6 + rgba[i * 4 + 2]) / 10;
    return grey;
  }, []);

  useEffect(() => stop, [stop]);
  return { start, stop, capture, thumbnail, active, supported };
}

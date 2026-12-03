import { useCallback, useEffect, useRef, useState } from "react";

export type CameraFailure = "denied" | "unavailable";
type Facing = "environment" | "user";

/** Phones and tablets have a rear camera worth asking for; laptops and desktops only have the front one. */
export const isHandheld = () =>
  typeof navigator !== "undefined" && (/Android|iPhone|iPad|iPod|Mobile/i.test(navigator.userAgent) || (navigator.maxTouchPoints > 1 && /Macintosh/.test(navigator.userAgent)));

/**
 * Camera for explicit captures. Opens on start(), never records, and releases the device on stop() and unmount.
 * Tries the requested side first, then any camera, so laptops (front camera only, or virtual cameras) still open.
 */
export function useCamera() {
  const video = useRef<HTMLVideoElement | null>(null);
  const stream = useRef<MediaStream | null>(null);
  const generation = useRef(0);
  const [active, setActive] = useState(false);
  const [error, setError] = useState<"" | CameraFailure>("");
  const [facing, setFacing] = useState<Facing>("user");
  const [devices, setDevices] = useState<MediaDeviceInfo[]>([]);
  const [deviceId, setDeviceId] = useState("");

  const release = useCallback(() => {
    stream.current?.getTracks().forEach((t) => t.stop());
    stream.current = null;
    if (video.current) video.current.srcObject = null;
    setActive(false);
  }, []);
  const stop = useCallback(() => { generation.current++; release(); }, [release]);

  const open = async (constraints: MediaTrackConstraints | true) =>
    navigator.mediaDevices.getUserMedia({ video: constraints, audio: false });

  /** true when the camera is on, the failure reason, or null when a stop()/newer start() superseded this call. */
  const start = useCallback(async (wanted?: Facing, id?: string): Promise<true | CameraFailure | null> => {
    const gen = ++generation.current;
    setError("");
    if (!navigator.mediaDevices?.getUserMedia) { setError("unavailable"); return "unavailable"; }
    const side: Facing = wanted ?? (isHandheld() ? "environment" : "user");
    const attempts: (MediaTrackConstraints | true)[] = id
      ? [{ deviceId: { exact: id } }, true]
      : [{ facingMode: side, width: { ideal: 1280 }, height: { ideal: 720 } }, { width: { ideal: 1280 } }, true];
    let media: MediaStream | null = null;
    let failure: CameraFailure = "unavailable";
    for (const c of attempts) {
      try { media = await open(c); break; }
      catch (e) {
        if (e instanceof DOMException && (e.name === "NotAllowedError" || e.name === "SecurityError")) { failure = "denied"; break; }
      }
    }
    if (gen !== generation.current) { media?.getTracks().forEach((t) => t.stop()); return null; }
    if (!media) { setError(failure); release(); return failure; }
    stream.current?.getTracks().forEach((t) => t.stop());
    stream.current = media;
    const track = media.getVideoTracks()[0];
    const settings = track?.getSettings?.() ?? {};
    setFacing(settings.facingMode === "environment" ? "environment" : settings.facingMode === "user" ? "user" : side === "environment" && isHandheld() ? "environment" : "user");
    setDeviceId(settings.deviceId ?? "");
    navigator.mediaDevices.enumerateDevices?.().then((all) => setDevices(all.filter((d) => d.kind === "videoinput"))).catch(() => {});
    if (video.current) { video.current.srcObject = media; await video.current.play().catch(() => {}); }
    if (gen !== generation.current) return null;
    setActive(true);
    return true;
  }, [release]);

  /** Next camera in the list (front/back on phones, any extra webcam on laptops). */
  const switchCamera = useCallback(async () => {
    if (devices.length > 1) {
      const i = devices.findIndex((d) => d.deviceId === deviceId);
      return start(undefined, devices[(i + 1) % devices.length].deviceId);
    }
    return start(facing === "user" ? "environment" : "user");
  }, [devices, deviceId, facing, start]);

  const bind = useCallback((element: HTMLVideoElement | null) => {
    video.current = element;
    if (element && stream.current && element.srcObject !== stream.current) {
      element.srcObject = stream.current;
      void element.play().catch(() => {});
    }
  }, []);

  const capture = useCallback(async (max = 1600, quality = 0.88): Promise<Blob | null> => {
    const v = video.current;
    if (!v || !v.videoWidth) return null;
    const scale = Math.min(1, max / Math.max(v.videoWidth, v.videoHeight));
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(v.videoWidth * scale); canvas.height = Math.round(v.videoHeight * scale);
    canvas.getContext("2d")!.drawImage(v, 0, 0, canvas.width, canvas.height);
    return new Promise((resolve) => canvas.toBlob((b) => resolve(b), "image/jpeg", quality));
  }, []);

  /** A tiny 32×24 grey thumbnail of the current frame, to notice when the scene changes. */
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
  const element = useCallback(() => video.current, []);
  return { bind, element, start, stop, capture, thumbnail, switchCamera, active, error, facing, mirrored: active && facing === "user", canSwitch: devices.length > 1 || isHandheld() };
}

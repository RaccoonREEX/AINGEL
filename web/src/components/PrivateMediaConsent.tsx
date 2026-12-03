import type { Profile } from "../types";

/** Open access since 2026-11-25: no per-capture declarations. Kept so older screens compile. */
export function canTestPrivateMedia(_profile: Profile, _kind: "image" | "audio") { return true; }
export function imageTestFields(_profile: Profile, _confirmed: boolean, _synthetic: boolean) { return {}; }
export function audioTestFields(_profile: Profile, _confirmed: boolean, _synthetic: boolean) { return {}; }
export default function PrivateMediaConsent(_props: { profile: Profile; kind: "image" | "audio"; checked: boolean; onChange: (value: boolean) => void; disabled?: boolean }) {
  return null;
}

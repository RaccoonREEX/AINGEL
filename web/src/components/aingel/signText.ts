import { api } from "../../api";
import { GLOSS_VOCABULARY, buildSentence, glossSeq, type SignId } from "./signLexicon";

const cache = new Map<string, SignId[]>();

/** Signs for a sentence: Gemini picks them by meaning; the local word rule when it is slow or unavailable. */
export async function textToSigns(profileId: string, value: string, timeoutMs = 6000): Promise<{ seq: SignId[]; byMeaning: boolean } | null> {
  const text = value.trim().slice(0, 300);
  if (!text) return null;
  const key = text.toLowerCase();
  const hit = cache.get(key);
  if (hit) return { seq: hit, byMeaning: true };
  const asked = api<{ gloss: unknown }>(`profiles/${profileId}/signs/gloss/`, "POST", { text, vocabulary: GLOSS_VOCABULARY })
    .then((reply) => glossSeq(reply.gloss)).catch(() => null);
  const seq = await Promise.race([asked, new Promise<null>((done) => window.setTimeout(() => done(null), timeoutMs))]);
  if (seq?.length) {
    cache.set(key, seq);
    if (cache.size > 128) cache.delete(cache.keys().next().value!);
    return { seq, byMeaning: true };
  }
  const built = buildSentence(text);
  return built ? { seq: built.seq, byMeaning: false } : null;
}

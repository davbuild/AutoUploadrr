const ID = /^[\w-]{6,15}$/;
const IN_URL = /(?:youtu\.be\/|youtube\.com\/(?:watch\?(?:.*&)?v=|embed\/|shorts\/))([\w-]{6,15})/;

/** The id of a YouTube video from its address or from the bare id; null when it is neither. */
export function youtubeId(text: string): string | null {
  const t = text.trim();
  if (ID.test(t)) return t;
  return IN_URL.exec(t)?.[1] ?? null;
}

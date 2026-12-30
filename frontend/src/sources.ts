export const MAX_BATCH = 1000;

export interface ParsedSources {
  sources: string[];
  duplicates: number;
  tooMany: boolean;
}

/**
 * One path per line. Blank lines and lines starting with # (comments) are skipped, repeated
 * lines are collapsed, and more than MAX_BATCH distinct entries are flagged so nothing is created
 * half way.
 */
export function parseSources(text: string): ParsedSources {
  const lines = text.split(/\r?\n/).map((l) => l.trim()).filter((l) => l && !l.startsWith("#"));
  const sources = [...new Set(lines)];
  return { sources, duplicates: lines.length - sources.length, tooMany: sources.length > MAX_BATCH };
}

/** Add one source line to the text of the form, on its own line and without repeating it. */
export function addSource(text: string, source: string): string {
  const lines = text.split(/\r?\n/).map((l) => l.trim()).filter(Boolean);
  return (lines.includes(source) ? lines : [...lines, source]).join("\n");
}

/** "1.4 GB", "820 MB"... for the size of a file being sent. */
export function fmtSize(bytes: number): string {
  const units = ["B", "KB", "MB", "GB", "TB"];
  let value = bytes, i = 0;
  while (value >= 1024 && i < units.length - 1) { value /= 1024; i++; }
  return `${i === 0 ? value : value.toFixed(value >= 100 ? 0 : 1)} ${units[i]}`;
}

const VIDEO = /\.(mkv|mp4|m4v|avi|ts|m2ts|mov|webm|vob)$/i;
// Games: ROMs and disc images, plus the archives they usually come in (the server checks what is inside).
const GAME = /\.(chd|gdi|scummvm|nes|fds|sfc|smc|gba|gb|gbc|n64|z64|v64|gen|smd|32x|sms|gg|pce|sgx|a26|a78|lnx|ws|wsc|ngp|ngc|d64|t64|adf|nds|3ds|cia|rvz|gcz|wbfs|wua|nsp|xci|nsz|xcz|cso|zip|7z|iso|cue|bin|img)$/i;

/** Whether the file looks like a video the server will accept, so the page can say no before sending gigabytes. */
export const isVideoName = (name: string): boolean => VIDEO.test(name);

/** A game image or archive, and not a video. */
export const isGameName = (name: string): boolean => !VIDEO.test(name) && GAME.test(name);

/** A video or a game (ROM, disc image or archive of one). */
export const isMediaName = (name: string): boolean => VIDEO.test(name) || GAME.test(name);

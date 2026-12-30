export type Shortcut = "approve" | "next" | "prev" | "help";

interface Target { tagName?: string; isContentEditable?: boolean }

export interface KeyLike { key: string; ctrlKey: boolean; metaKey: boolean; altKey: boolean; target: Target | EventTarget | null }

/** True when the key press is going into a field, where single letters must stay letters. */
export function isTyping(target: Target | EventTarget | null): boolean {
  const t = target as Target | null;
  if (!t) return false;
  const tag = (t.tagName ?? "").toUpperCase();
  return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || t.isContentEditable === true;
}

/**
 * What a key press asks for in the review screen. Ctrl/Cmd+Enter approves from anywhere (it cannot be typed by accident);
 * the single keys only work outside fields, and never with a modifier, so they do not fight the browser's own shortcuts.
 */
export function shortcutFor(e: KeyLike): Shortcut | null {
  if ((e.ctrlKey || e.metaKey) && !e.altKey && e.key === "Enter") return "approve";
  if (e.ctrlKey || e.metaKey || e.altKey || isTyping(e.target)) return null;
  switch (e.key) {
    case "j": case "J": return "next";
    case "k": case "K": return "prev";
    case "?": return "help";
    default: return null;
  }
}

export interface Neighbors { prev: number | null; next: number | null; position: number; total: number }

/** Where `current` sits among the jobs waiting for review, and which are before and after it. */
export function neighbors(ids: readonly number[], current: number): Neighbors {
  const index = ids.indexOf(current);
  if (index === -1) return { prev: null, next: null, position: 0, total: ids.length };
  return { prev: ids[index - 1] ?? null, next: ids[index + 1] ?? null, position: index + 1, total: ids.length };
}

export const SHORTCUT_HELP: [string, string][] = [
  ["Ctrl + Intro", "Aprobar y subir (como el botón)"],
  ["J", "Siguiente trabajo pendiente de revisión"],
  ["K", "Trabajo anterior"],
  ["?", "Mostrar u ocultar esta ayuda"],
  ["Esc", "Cerrar"],
];

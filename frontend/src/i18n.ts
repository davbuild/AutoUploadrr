import { useSyncExternalStore } from "react";
import { EN } from "./locales/en";
import { PATTERNS } from "./locales/patterns";

export type Lang = "es" | "en";

const KEY = "aur.lang";
const listeners = new Set<() => void>();

function detect(): Lang {
  try {
    const saved = localStorage.getItem(KEY);
    if (saved === "es" || saved === "en") return saved;
  } catch { /* storage blocked */ }
  return typeof navigator !== "undefined" && navigator.language && !navigator.language.toLowerCase().startsWith("es") ? "en" : "es";
}

let current: Lang = detect();

export const getLang = (): Lang => current;

export function setLang(lang: Lang): void {
  current = lang;
  try { localStorage.setItem(KEY, lang); } catch { /* it lasts until reload */ }
  if (typeof document !== "undefined") document.documentElement.lang = lang;
  listeners.forEach((l) => l());
}

export function applyLang(): void {
  if (typeof document !== "undefined") document.documentElement.lang = current;
}

/** Re-render when the language changes. */
export function useLang(): Lang {
  return useSyncExternalStore((cb) => { listeners.add(cb); return () => { listeners.delete(cb); }; }, getLang);
}

function viaPattern(es: string): string | undefined {
  for (const [pattern, english] of PATTERNS) {
    const m = pattern.exec(es);
    if (m) return english.replace(/\$(\d)/g, (_, i: string) => m[Number(i)] ?? "");
  }
  return undefined;
}

/** The text for the current language. The Spanish text is the key; anything not translated stays in Spanish.
 *  `{name}` marks a value to fill in: t("Crear {n} trabajos", { n: 3 }). */
export function t(es: string, vars?: Record<string, string | number | null | undefined>, lang: Lang = current): string {
  const text = lang === "en" ? (EN[es] ?? viaPattern(es) ?? es) : es;
  return vars ? text.replace(/\{(\w+)\}/g, (whole, name: string) => (name in vars ? String(vars[name] ?? "") : whole)) : text;
}

/** The names of the `{values}` a text expects, sorted: a translation must ask for the same ones as the original. */
export function placeholders(text: string): string[] {
  return [...text.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort();
}

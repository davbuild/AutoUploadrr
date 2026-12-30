import { t } from "./i18n";
export interface Existing {
  name: string; size: number; resolution: string | null; type: string | null; season: number | null; episode: number | null;
  seeders: number | null; link: string | null;
}

export interface TrackerLookup { tracker: string; items: Existing[]; total: number; error: string | null }

export type Verdict = "free" | "taken" | "unknown";

/** Whether a tracker already has the title: it answered with releases, answered with none, or could not be asked. */
export function verdictOf(row: TrackerLookup): Verdict {
  if (row.error) return "unknown";
  return row.total > 0 ? "taken" : "free";
}

/** One line for a tracker: "3 releases (1080p WEB-DL, 2160p WEB-DL)", "Nada", or why it could not be checked. */
export function describeLookup(row: TrackerLookup): string {
  if (row.error) return t("No se pudo comprobar: {error}", { error: row.error });
  if (row.total === 0) return t("Todavía no está");
  const kinds = [...new Set(row.items.map((i) => [i.resolution, i.type].filter(Boolean).join(" ")).filter(Boolean))];
  const head = row.total === 1 ? t("1 release") : t("{n} releases", { n: row.total });
  return kinds.length ? `${head} (${kinds.slice(0, 4).join(", ")}${kinds.length > 4 ? "…" : ""})` : head;
}

/** What the page should say overall, so the answer is one glance away. */
export function overall(rows: TrackerLookup[]): { tone: "ok" | "warn" | "bad"; text: string } {
  const taken = rows.filter((r) => verdictOf(r) === "taken").map((r) => r.tracker);
  const unknown = rows.filter((r) => verdictOf(r) === "unknown").map((r) => r.tracker);
  if (taken.length === 0 && unknown.length === 0) return { tone: "ok", text: t("Ningún tracker lo tiene: puedes seguir.") };
  if (taken.length === 0) return { tone: "warn", text: t("Sin duplicados en los que respondieron; no se pudo comprobar {names}.", { names: unknown.join(", ") }) };
  return { tone: "bad", text: t("Ya existe en {names}. Mira abajo si es la misma calidad antes de subir.", { names: taken.join(", ") }) };
}

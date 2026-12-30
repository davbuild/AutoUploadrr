/** Logic behind the browser notifications: which status changes deserve one, and the per-browser preferences. */

export type NotifyEvent = "review" | "done" | "failed";

export interface Prefs { enabled: boolean; review: boolean; done: boolean; failed: boolean }

export const DEFAULT_PREFS: Prefs = { enabled: false, review: true, done: false, failed: true };

const KEY = "aur.notify";

const EVENT_OF: Record<string, NotifyEvent | undefined> = { awaiting_review: "review", done: "done", failed: "failed" };

export const EVENT_TEXT: Record<NotifyEvent, string> = {
  review: "Listo para revisar",
  done: "Subida completada",
  failed: "El trabajo falló",
};

export function loadPrefs(storage: Pick<Storage, "getItem"> | null = safeStorage()): Prefs {
  try {
    const raw = storage?.getItem(KEY);
    if (!raw) return { ...DEFAULT_PREFS };
    const data = JSON.parse(raw) as Partial<Prefs>;
    return {
      enabled: data.enabled === true,
      review: data.review !== false,
      done: data.done === true,
      failed: data.failed !== false,
    };
  } catch {
    return { ...DEFAULT_PREFS };
  }
}

export function savePrefs(prefs: Prefs, storage: Pick<Storage, "setItem"> | null = safeStorage()): void {
  try { storage?.setItem(KEY, JSON.stringify(prefs)); } catch { /* storage blocked: the choice just lasts until reload */ }
}

function safeStorage(): Storage | null {
  try { return typeof localStorage === "undefined" ? null : localStorage; } catch { return null; }
}

export interface Seen { id: number; status: string }

/**
 * Jobs that just reached a status worth telling about. `previous` is what the last poll saw (null on the first poll, which
 * only records a baseline so opening the panel never floods you with old news). A job that was not in the last poll at all
 * counts as new, so one that was created and reached review between two polls is not missed.
 */
export function detectChanges(previous: Map<number, string> | null, jobs: Seen[], wanted: Prefs): { id: number; event: NotifyEvent }[] {
  if (previous === null) return [];
  const out: { id: number; event: NotifyEvent }[] = [];
  for (const job of jobs) {
    const event = EVENT_OF[job.status];
    if (!event || !wanted[event]) continue;
    if (previous.get(job.id) === job.status) continue;
    out.push({ id: job.id, event });
  }
  return out;
}

export const snapshot = (jobs: Seen[]): Map<number, string> => new Map(jobs.map((j) => [j.id, j.status]));

export function pendingReview(jobs: Seen[]): number {
  return jobs.filter((j) => j.status === "awaiting_review").length;
}

export function titleWithBadge(base: string, pending: number): string {
  return pending > 0 ? `(${pending}) ${base}` : base;
}

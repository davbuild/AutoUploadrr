import type { BatchResult } from "./api";
import { t } from "./i18n";

export type BatchAction = "cancel" | "retry" | "delete" | "priority" | "approve";

const ACTION_PAST: Record<BatchAction, string> = {
  approve: "aprobados y en cola", cancel: "cancelados", retry: "reintentados", delete: "borrados", priority: "con la prioridad cambiada",
};

/** One sentence for the notice after a batch: how many went through and why the others did not. */
export function summarize(action: BatchAction, result: BatchResult): { ok: boolean; text: string } {
  const head = t("{done} trabajo(s) {what}", { done: result.done, what: t(ACTION_PAST[action]) });
  if (result.failed === 0) return { ok: true, text: `${head}.` };
  const why = [...new Set(result.results.filter((r) => !r.ok).map((r) => r.message))].slice(0, 3).join("; ");
  return { ok: result.done > 0, text: t("{head}; {failed} no se pudieron ({why}).", { head, failed: result.failed, why }) };
}

/** Selection after toggling one id. */
export function toggled(selected: ReadonlySet<number>, id: number): Set<number> {
  const next = new Set(selected);
  if (next.has(id)) next.delete(id); else next.add(id);
  return next;
}

/** Select every id on the page, or none when they are all selected already. */
export function togglePage(selected: ReadonlySet<number>, pageIds: number[]): Set<number> {
  const all = pageIds.length > 0 && pageIds.every((id) => selected.has(id));
  const next = new Set(selected);
  for (const id of pageIds) { if (all) next.delete(id); else next.add(id); }
  return next;
}

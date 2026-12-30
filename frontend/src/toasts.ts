export type ToastKind = "ok" | "error";

export interface Toast { id: number; kind: ToastKind; text: string }

export const MAX_TOASTS = 4;

/** How long a toast stays: errors are read more slowly, and long texts need longer. */
export function lifetime(toast: Pick<Toast, "kind" | "text">): number {
  return Math.min(15_000, (toast.kind === "error" ? 7_000 : 4_000) + toast.text.length * 40);
}

/** Add a toast. The same message again replaces the earlier one instead of stacking, and only the newest few are kept. */
export function addToast(list: readonly Toast[], toast: Toast): Toast[] {
  const without = list.filter((t) => !(t.kind === toast.kind && t.text === toast.text));
  return [...without, toast].slice(-MAX_TOASTS);
}

export const removeToast = (list: readonly Toast[], id: number): Toast[] => list.filter((t) => t.id !== id);

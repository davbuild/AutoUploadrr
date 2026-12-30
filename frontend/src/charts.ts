export interface Day { date: string; done: number; failed: number }

export interface Bar { x: number; width: number; doneY: number; doneH: number; failedY: number; failedH: number; day: Day }

/** A round number at or above `n` (1, 2, 5, 10, 20, 50...), so the top of a chart reads cleanly. */
export function niceMax(n: number): number {
  if (n <= 1) return 1;
  const magnitude = 10 ** Math.floor(Math.log10(n));
  for (const step of [1, 2, 5, 10]) if (n <= step * magnitude) return step * magnitude;
  return 10 * magnitude;
}

/** Stacked bars (finished, then failed on top) laid out in a `width` x `height` box with a gap between them. */
export function barGeometry(days: readonly Day[], width: number, height: number, gap = 3): { bars: Bar[]; max: number } {
  const max = niceMax(Math.max(0, ...days.map((d) => d.done + d.failed)));
  const slot = days.length ? width / days.length : width;
  const barWidth = Math.max(1, slot - gap);
  const bars = days.map((day, i) => {
    const doneH = (day.done / max) * height;
    const failedH = (day.failed / max) * height;
    return { x: i * slot + gap / 2, width: barWidth, doneH, failedH, doneY: height - doneH, failedY: height - doneH - failedH, day };
  });
  return { bars, max };
}

/** "1 h 05 min", "12 min", "45 s" or an em dash when there is nothing to average. */
export function fmtDuration(seconds: number | null): string {
  if (seconds === null || !Number.isFinite(seconds)) return "—";
  if (seconds < 60) return `${Math.round(seconds)} s`;
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes} min`;
  return `${Math.floor(minutes / 60)} h ${String(minutes % 60).padStart(2, "0")} min`;
}

/** "2026-03-09" -> "9/3". */
export function shortDay(iso: string): string {
  const [, month, day] = iso.split("-");
  return `${Number(day)}/${Number(month)}`;
}

/** Share of `part` in `whole` as a CSS percentage, 0 when there is nothing to divide. */
export const percent = (part: number, whole: number): string => `${whole > 0 ? (part / whole) * 100 : 0}%`;

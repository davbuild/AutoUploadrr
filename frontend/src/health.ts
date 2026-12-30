/** How worried to be about the disk the uploads fill: "critical" below the configured minimum, "low" under a tenth free, otherwise "ok". */
export type DiskLevel = "ok" | "low" | "critical";

export function diskLevel(disk: { free: number; total: number; min_free: number }): DiskLevel {
  if (disk.min_free > 0 && disk.free < disk.min_free) return "critical";
  if (disk.total > 0 && disk.free / disk.total < 0.1) return "low";
  return "ok";
}

/** Share of the disk in use, 0–100. */
export function diskUsedPercent(disk: { free: number; total: number }): number {
  if (disk.total <= 0) return 0;
  return Math.min(100, Math.max(0, Math.round(((disk.total - disk.free) / disk.total) * 100)));
}

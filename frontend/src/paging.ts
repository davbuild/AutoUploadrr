export const PAGE_SIZE = 20;

export interface PageInfo {
  first: number;      // 1-based number of the first row shown (0 when empty)
  last: number;
  hasPrev: boolean;
  hasNext: boolean;
  pages: number;
}

export function pageInfo(offset: number, shown: number, total: number, size = PAGE_SIZE): PageInfo {
  return {
    first: shown === 0 ? 0 : offset + 1,
    last: offset + shown,
    hasPrev: offset > 0,
    hasNext: offset + shown < total,
    pages: Math.max(1, Math.ceil(total / size)),
  };
}

/** If the list shrank (jobs deleted elsewhere) and this page no longer exists, go to the last real one. */
export function clampOffset(offset: number, total: number, size = PAGE_SIZE): number {
  if (total <= 0 || offset < total) return Math.max(0, offset);
  return Math.floor((total - 1) / size) * size;
}

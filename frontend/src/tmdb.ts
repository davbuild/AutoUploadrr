export type TmdbKind = "movie" | "tv";

/**
 * Accepts a TMDb page URL (kind and id are in the path) or a bare id (the kind comes from the
 * caller). Returns null for anything else, so nothing odd is ever sent to the server.
 */
export function parseTmdb(input: string, fallbackKind: TmdbKind): { id: number; kind: TmdbKind } | null {
  const text = input.trim();
  const url = text.match(/^https?:\/\/(?:www\.)?themoviedb\.org\/(movie|tv)\/(\d{1,9})(?:[-/?#].*)?$/i);
  if (url) return { kind: url[1].toLowerCase() as TmdbKind, id: Number(url[2]) };
  const bare = text.match(/^(\d{1,9})$/);
  if (bare && Number(bare[1]) > 0) return { kind: fallbackKind, id: Number(bare[1]) };
  return null;
}

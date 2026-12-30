/** Telling which torrents of a tracker were uploaded by this app and which by hand. */

interface Made { url: string | null; kind: "movie" | "tv" | "game"; tmdb_id: number | null; season: number | null; episode: number | null }
interface OnTracker { link: string | null; kind: "movie" | "tv"; tmdb_id: number | null; season: number | null; episode: number | null }

/** The torrent id in a link: the tracker answers an upload with its download link (…/download/123.key), the listing gives the details one (…/torrents/123). */
export const torrentId = (url: string | null): string | null => /\/(\d+)(?:[./?#]|$)/.exec((url ?? "").split("?")[0])?.[1] ?? null;

/** The upload of this app that a torrent on the tracker comes from: the same torrent id, or else the same title, season and episode
 * (the tracker numbers a whole season as episode 0, this app leaves it empty). */
export function madeHere<U extends Made>(item: OnTracker, uploads: U[]): U | undefined {
  const id = torrentId(item.link);
  const byId = id ? uploads.find((u) => torrentId(u.url) === id) : undefined;
  if (byId || !item.tmdb_id) return byId;
  return uploads.find((u) => u.tmdb_id === item.tmdb_id && u.kind === item.kind
    && (u.season ?? 0) === (item.season ?? 0) && (u.episode ?? 0) === (item.episode ?? 0));
}

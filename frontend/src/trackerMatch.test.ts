import { describe, expect, it } from "vitest";
import { madeHere, torrentId } from "./trackerMatch";

const up = (url: string | null, extra = {}) => ({ url, kind: "tv" as const, tmdb_id: 100, season: 1 as number | null, episode: null as number | null, ...extra });
const seen = (link: string | null, extra = {}) => ({ link, kind: "tv" as const, tmdb_id: 100, season: 1 as number | null, episode: 0 as number | null, ...extra });

describe("torrentId", () => {
  it("reads the id from a details link and from a download link", () => {
    expect(torrentId("https://t.example/torrents/4521")).toBe("4521");
    expect(torrentId("https://t.example/torrent/download/4521.abcdef0123")).toBe("4521");
    expect(torrentId("https://t.example/torrents/4521?x=1")).toBe("4521");
    expect(torrentId(null)).toBeNull();
    expect(torrentId("https://t.example/")).toBeNull();
  });
});

describe("madeHere", () => {
  it("matches the upload whose download link has the same torrent id as the listed one", () => {
    const a = up("https://t.example/torrent/download/4521.key"), b = up("https://t.example/torrent/download/9.key");
    expect(madeHere(seen("https://t.example/torrents/4521"), [b, a])).toBe(a);
  });
  it("falls back to the same title, season and episode when the links say nothing", () => {
    const a = up("");
    expect(madeHere(seen("https://t.example/torrents/77"), [a])).toBe(a);                       // a season pack: episode 0 there, empty here
    expect(madeHere(seen("https://t.example/torrents/77", { episode: 3 }), [a])).toBeUndefined();
    expect(madeHere(seen("https://t.example/torrents/77", { tmdb_id: 5 }), [a])).toBeUndefined();
    expect(madeHere(seen("https://t.example/torrents/77", { season: 2 }), [a])).toBeUndefined();
  });
  it("does not claim a torrent with no title information and a different id", () => {
    expect(madeHere(seen("https://t.example/torrents/77", { tmdb_id: null }), [up("https://t.example/torrent/download/1.k")])).toBeUndefined();
  });
});

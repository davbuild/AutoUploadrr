import { describe, expect, it } from "vitest";
import { MAX_BATCH, addSource, fmtSize, isMediaName, isVideoName, parseSources } from "./sources";

describe("parseSources", () => {
  it("reads one entry per line and trims them", () => {
    expect(parseSources("  https://a.example/1  \r\n/media/downloads/x.mkv\n").sources).toEqual([
      "https://a.example/1",
      "/media/downloads/x.mkv",
    ]);
  });

  it("skips blank lines and # comments", () => {
    const out = parseSources("# my list\n\nhttps://a.example/1\n   \n#https://off.example\nhttps://b.example/2");
    expect(out.sources).toEqual(["https://a.example/1", "https://b.example/2"]);
  });

  it("collapses repeated lines and reports how many", () => {
    const out = parseSources("https://a/1\nhttps://a/1\nhttps://b/2\nhttps://a/1");
    expect(out.sources).toEqual(["https://a/1", "https://b/2"]);
    expect(out.duplicates).toBe(2);
  });

  it("flags a list longer than the limit instead of cutting it silently", () => {
    const many = Array.from({ length: MAX_BATCH + 1 }, (_, i) => `https://x.example/${i}`).join("\n");
    expect(parseSources(many).tooMany).toBe(true);
    expect(parseSources(many.split("\n").slice(0, MAX_BATCH).join("\n")).tooMany).toBe(false);
  });

  it("copes with empty input", () => {
    expect(parseSources("")).toEqual({ sources: [], duplicates: 0, tooMany: false });
  });
});

describe("uploads helpers", () => {
  it("adds a source on its own line without repeating it", () => {
    expect(addSource("", "/a.mkv")).toBe("/a.mkv");
    expect(addSource("https://x", "/a.mkv")).toBe("https://x\n/a.mkv");
    expect(addSource("/a.mkv\n\n", "/a.mkv")).toBe("/a.mkv");
  });

  it("formats sizes", () => {
    expect(fmtSize(0)).toBe("0 B");
    expect(fmtSize(1536)).toBe("1.5 KB");
    expect(fmtSize(820 * 1024 * 1024)).toBe("820 MB");
    expect(fmtSize(1.4 * 1024 ** 3)).toBe("1.4 GB");
  });

  it("knows which files are videos", () => {
    expect(isVideoName("Movie.2020.MKV")).toBe(true);
    expect(isVideoName("clip.mp4")).toBe(true);
    expect(isVideoName("notes.txt")).toBe(false);
    expect(isVideoName("mkv")).toBe(false);
  });
});

describe("isMediaName", () => {
  it("takes videos and games, not other files", () => {
    expect(isMediaName("Movie.mkv")).toBe(true);
    expect(isMediaName("Mario (Europe).zip")).toBe(true);
    expect(isMediaName("Zelda.GBA")).toBe(true);
    expect(isMediaName("notes.txt")).toBe(false);
  });
});

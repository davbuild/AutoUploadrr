import { describe, expect, it } from "vitest";
import { parseTmdb } from "./tmdb";

describe("parseTmdb", () => {
  it("reads kind and id from a TMDb URL", () => {
    expect(parseTmdb("https://www.themoviedb.org/movie/10378-big-buck-bunny", "tv")).toEqual({ id: 10378, kind: "movie" });
    expect(parseTmdb("https://www.themoviedb.org/tv/1234?language=es-ES", "movie")).toEqual({ id: 1234, kind: "tv" });
    expect(parseTmdb("  https://themoviedb.org/movie/5  ", "tv")).toEqual({ id: 5, kind: "movie" });
  });

  it("takes a bare id with the given kind", () => {
    expect(parseTmdb("10378", "movie")).toEqual({ id: 10378, kind: "movie" });
    expect(parseTmdb(" 77 ", "tv")).toEqual({ id: 77, kind: "tv" });
  });

  it("rejects everything else", () => {
    for (const bad of ["", "abc", "0", "-5", "12.5", "https://evil.example/movie/10", "https://www.themoviedb.org/person/3", "javascript:alert(1)"]) {
      expect(parseTmdb(bad, "movie"), bad).toBeNull();
    }
  });
});

import { describe, expect, it } from "vitest";
import { describeLookup, overall, verdictOf, type Existing, type TrackerLookup } from "./precheck";

const item = (resolution: string | null, type: string | null): Existing =>
  ({ name: "x", size: 1, resolution, type, season: null, episode: null, seeders: 1, link: null });
const row = (tracker: string, items: Existing[], total = items.length, error: string | null = null): TrackerLookup => ({ tracker, items, total, error });

describe("verdictOf", () => {
  it("separates free, taken and unknown", () => {
    expect(verdictOf(row("A", []))).toBe("free");
    expect(verdictOf(row("A", [item("1080p", "WEB-DL")]))).toBe("taken");
    expect(verdictOf(row("A", [], 0, "La API key fue rechazada"))).toBe("unknown");
  });

  it("counts a cut-off list as taken", () => {
    expect(verdictOf(row("A", [], 40))).toBe("taken");
  });
});

describe("describeLookup", () => {
  it("lists the distinct qualities", () => {
    expect(describeLookup(row("A", [item("1080p", "WEB-DL"), item("1080p", "WEB-DL"), item("2160p", "Remux")]))).toBe("3 releases (1080p WEB-DL, 2160p Remux)");
  });

  it("uses the singular and copes with missing fields", () => {
    expect(describeLookup(row("A", [item(null, null)]))).toBe("1 release");
    expect(describeLookup(row("A", [item("720p", null)]))).toBe("1 release (720p)");
  });

  it("says when there is nothing, and why a check failed", () => {
    expect(describeLookup(row("A", []))).toBe("Todavía no está");
    expect(describeLookup(row("A", [], 0, "El tracker respondió HTTP 503"))).toBe("No se pudo comprobar: El tracker respondió HTTP 503");
  });

  it("does not list endless qualities", () => {
    const many = ["480p", "576p", "720p", "1080p", "2160p"].map((r) => item(r, "WEB-DL"));
    expect(describeLookup(row("A", many))).toBe("5 releases (480p WEB-DL, 576p WEB-DL, 720p WEB-DL, 1080p WEB-DL…)");
  });
});

describe("overall", () => {
  it("is good news only when everyone answered and nobody has it", () => {
    expect(overall([row("A", []), row("B", [])]).tone).toBe("ok");
  });

  it("warns when some could not be asked", () => {
    const out = overall([row("A", []), row("B", [], 0, "x")]);
    expect(out.tone).toBe("warn");
    expect(out.text).toContain("B");
  });

  it("is bad news when any tracker has it, even if another failed", () => {
    const out = overall([row("A", [item("1080p", "WEB-DL")]), row("B", [], 0, "x")]);
    expect(out.tone).toBe("bad");
    expect(out.text).toContain("A");
  });
});

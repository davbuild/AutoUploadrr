import { describe, expect, it } from "vitest";
import { summarize, toggled, togglePage } from "./batch";

describe("summarize", () => {
  it("reports a clean batch", () => {
    expect(summarize("cancel", { results: [], done: 3, failed: 0 })).toEqual({ ok: true, text: "3 trabajo(s) cancelados." });
  });

  it("explains the failures once each, and caps the reasons", () => {
    const results = [
      { id: 1, ok: false, message: "El trabajo ya ha terminado" }, { id: 2, ok: false, message: "El trabajo ya ha terminado" },
      { id: 3, ok: false, message: "No existe ese trabajo" }, { id: 4, ok: false, message: "a" }, { id: 5, ok: false, message: "b" },
    ];
    const out = summarize("retry", { results, done: 1, failed: 5 });
    expect(out.ok).toBe(true);
    expect(out.text).toBe("1 trabajo(s) reintentados; 5 no se pudieron (El trabajo ya ha terminado; No existe ese trabajo; a).");
  });

  it("is not a success when nothing went through", () => {
    expect(summarize("delete", { results: [{ id: 1, ok: false, message: "x" }], done: 0, failed: 1 }).ok).toBe(false);
  });
});

describe("selection", () => {
  it("toggles one id without touching the original", () => {
    const start = new Set([1]);
    expect([...toggled(start, 2)].sort()).toEqual([1, 2]);
    expect([...toggled(start, 1)]).toEqual([]);
    expect([...start]).toEqual([1]);
  });

  it("selects the whole page, then clears just that page", () => {
    expect([...togglePage(new Set([9]), [1, 2, 3])].sort()).toEqual([1, 2, 3, 9]);
    expect([...togglePage(new Set([1, 2, 3, 9]), [1, 2, 3])]).toEqual([9]);
    expect([...togglePage(new Set([1]), [1, 2])].sort()).toEqual([1, 2]);   // partly selected -> select all of it
    expect([...togglePage(new Set(), [])]).toEqual([]);
  });
});

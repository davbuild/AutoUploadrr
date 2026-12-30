import { describe, expect, it } from "vitest";
import { MAX_TOASTS, addToast, lifetime, removeToast, type Toast } from "./toasts";

const t = (id: number, text = `m${id}`, kind: Toast["kind"] = "ok"): Toast => ({ id, kind, text });

describe("addToast", () => {
  it("appends in order", () => {
    expect(addToast([t(1)], t(2)).map((x) => x.id)).toEqual([1, 2]);
  });

  it("replaces the same message instead of stacking copies", () => {
    expect(addToast([t(1, "Guardado"), t(2, "otro")], t(3, "Guardado")).map((x) => x.id)).toEqual([2, 3]);
  });

  it("does not merge the same text of different kinds", () => {
    expect(addToast([t(1, "x", "ok")], t(2, "x", "error"))).toHaveLength(2);
  });

  it("keeps only the newest few", () => {
    let list: Toast[] = [];
    for (let i = 1; i <= MAX_TOASTS + 3; i++) list = addToast(list, t(i));
    expect(list.map((x) => x.id)).toEqual([4, 5, 6, 7]);
  });

  it("does not modify the list it was given", () => {
    const start = [t(1)];
    addToast(start, t(2));
    expect(start).toHaveLength(1);
  });
});

describe("removeToast", () => {
  it("drops one by id", () => {
    expect(removeToast([t(1), t(2)], 1).map((x) => x.id)).toEqual([2]);
    expect(removeToast([t(1)], 9)).toHaveLength(1);
  });
});

describe("lifetime", () => {
  it("keeps errors longer than confirmations and long texts longer than short ones", () => {
    expect(lifetime(t(1, "ok", "error"))).toBeGreaterThan(lifetime(t(1, "ok", "ok")));
    expect(lifetime(t(1, "x".repeat(100)))).toBeGreaterThan(lifetime(t(1, "x")));
  });

  it("never lasts more than 15 seconds", () => {
    expect(lifetime(t(1, "x".repeat(5000), "error"))).toBe(15_000);
  });
});

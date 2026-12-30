import { describe, expect, it } from "vitest";
import { barGeometry, fmtDuration, niceMax, percent, shortDay } from "./charts";

describe("niceMax", () => {
  it("rounds up to 1, 2, 5 or 10 times a power of ten", () => {
    expect([0, 1, 2, 3, 5, 6, 11, 21, 51, 99, 100, 101].map(niceMax)).toEqual([1, 1, 2, 5, 5, 10, 20, 50, 100, 100, 100, 200]);
  });
});

describe("barGeometry", () => {
  const days = [{ date: "2026-03-01", done: 2, failed: 0 }, { date: "2026-03-02", done: 3, failed: 1 }, { date: "2026-03-03", done: 0, failed: 0 }];

  it("scales to a round maximum and stacks failures on top", () => {
    const { bars, max } = barGeometry(days, 300, 100, 0);
    expect(max).toBe(5);
    expect(bars[0]).toMatchObject({ doneH: 40, failedH: 0, doneY: 60 });
    expect(bars[1]).toMatchObject({ doneH: 60, failedH: 20, doneY: 40, failedY: 20 });
    expect(bars[2]).toMatchObject({ doneH: 0, failedH: 0 });
  });

  it("spreads the bars evenly with a gap between them", () => {
    const { bars } = barGeometry(days, 300, 100, 10);
    expect(bars.map((b) => b.x)).toEqual([5, 105, 205]);
    expect(bars.every((b) => b.width === 90)).toBe(true);
  });

  it("copes with no data", () => {
    expect(barGeometry([], 300, 100)).toEqual({ bars: [], max: 1 });
    const { bars, max } = barGeometry([{ date: "2026-03-01", done: 0, failed: 0 }], 100, 50);
    expect(max).toBe(1);
    expect(bars[0].doneH).toBe(0);
  });
});

describe("labels", () => {
  it("formats durations", () => {
    expect([null, 12, 59.6, 60, 90, 3540, 3600, 3900, 7384].map(fmtDuration)).toEqual(["—", "12 s", "60 s", "1 min", "2 min", "59 min", "1 h 00 min", "1 h 05 min", "2 h 03 min"]);
  });

  it("shortens dates", () => {
    expect(shortDay("2026-03-09")).toBe("9/3");
    expect(shortDay("2026-12-31")).toBe("31/12");
  });

  it("computes shares without dividing by zero", () => {
    expect(percent(1, 4)).toBe("25%");
    expect(percent(0, 0)).toBe("0%");
  });
});

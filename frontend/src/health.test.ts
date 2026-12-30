import { describe, expect, it } from "vitest";
import { diskLevel, diskUsedPercent } from "./health";

const GB = 1024 ** 3;

describe("diskLevel", () => {
  it("is critical below the configured minimum", () => {
    expect(diskLevel({ free: 4 * GB, total: 100 * GB, min_free: 5 * GB })).toBe("critical");
  });
  it("is low under a tenth free even without a minimum", () => {
    expect(diskLevel({ free: 9 * GB, total: 100 * GB, min_free: 0 })).toBe("low");
  });
  it("is ok otherwise, and a zero minimum never blocks", () => {
    expect(diskLevel({ free: 50 * GB, total: 100 * GB, min_free: 5 * GB })).toBe("ok");
    expect(diskLevel({ free: 0, total: 0, min_free: 0 })).toBe("ok");
  });
});

describe("diskUsedPercent", () => {
  it("rounds and stays within 0-100", () => {
    expect(diskUsedPercent({ free: 25 * GB, total: 100 * GB })).toBe(75);
    expect(diskUsedPercent({ free: 0, total: 0 })).toBe(0);
    expect(diskUsedPercent({ free: 200, total: 100 })).toBe(0);
  });
});

import { describe, expect, it } from "vitest";
import { DEFAULT_PREFS, detectChanges, loadPrefs, pendingReview, savePrefs, snapshot, titleWithBadge, type Prefs } from "./notifier";

const all: Prefs = { enabled: true, review: true, done: true, failed: true };
const jobs = (...pairs: [number, string][]) => pairs.map(([id, status]) => ({ id, status }));

function fakeStorage(initial?: string) {
  let value = initial ?? null;
  return { getItem: () => value, setItem: (_: string, v: string) => { value = v; }, get value() { return value; } };
}

describe("detectChanges", () => {
  it("never notifies on the first poll: it only records a baseline", () => {
    expect(detectChanges(null, jobs([1, "awaiting_review"], [2, "failed"]), all)).toEqual([]);
  });

  it("notifies when a job reaches review, completes or fails", () => {
    const before = snapshot(jobs([1, "processing"], [2, "uploading"], [3, "processing"]));
    const now = jobs([1, "awaiting_review"], [2, "done"], [3, "failed"]);
    expect(detectChanges(before, now, all)).toEqual([
      { id: 1, event: "review" }, { id: 2, event: "done" }, { id: 3, event: "failed" },
    ]);
  });

  it("does not repeat a job whose status has not changed", () => {
    const before = snapshot(jobs([1, "awaiting_review"], [2, "failed"]));
    expect(detectChanges(before, jobs([1, "awaiting_review"], [2, "failed"]), all)).toEqual([]);
  });

  it("counts a job the last poll never saw as new, so a quick one is not missed", () => {
    expect(detectChanges(snapshot(jobs([1, "done"])), jobs([1, "done"], [9, "awaiting_review"]), all)).toEqual([{ id: 9, event: "review" }]);
  });

  it("only reports what the user asked for", () => {
    const before = snapshot(jobs([1, "processing"], [2, "uploading"], [3, "processing"]));
    const now = jobs([1, "awaiting_review"], [2, "done"], [3, "failed"]);
    expect(detectChanges(before, now, { ...all, review: false, failed: false })).toEqual([{ id: 2, event: "done" }]);
    expect(detectChanges(before, now, { ...all, review: false, done: false, failed: false })).toEqual([]);
  });

  it("ignores statuses that are not news", () => {
    const before = snapshot(jobs([1, "queued"]));
    expect(detectChanges(before, jobs([1, "processing"], [2, "queued"], [3, "cancelled"]), all)).toEqual([]);
  });

  it("tells a retried job again when it reaches the status once more", () => {
    const failedOnce = snapshot(jobs([1, "failed"]));
    const retrying = snapshot(jobs([1, "processing"]));
    expect(detectChanges(failedOnce, jobs([1, "processing"]), all)).toEqual([]);
    expect(detectChanges(retrying, jobs([1, "failed"]), all)).toEqual([{ id: 1, event: "failed" }]);
  });
});

describe("preferences", () => {
  it("default to off, telling about review and failures", () => {
    expect(loadPrefs(fakeStorage())).toEqual(DEFAULT_PREFS);
    expect(DEFAULT_PREFS).toEqual({ enabled: false, review: true, done: false, failed: true });
  });

  it("are saved and read back", () => {
    const storage = fakeStorage();
    savePrefs({ enabled: true, review: false, done: true, failed: true }, storage);
    expect(loadPrefs(storage)).toEqual({ enabled: true, review: false, done: true, failed: true });
  });

  it("survive garbage, blocked storage and partial data", () => {
    expect(loadPrefs(fakeStorage("not json"))).toEqual(DEFAULT_PREFS);
    expect(loadPrefs(fakeStorage('{"enabled":"yes"}'))).toEqual(DEFAULT_PREFS);
    expect(loadPrefs(fakeStorage('{"enabled":true}'))).toEqual({ enabled: true, review: true, done: false, failed: true });
    expect(loadPrefs({ getItem: () => { throw new Error("blocked"); } })).toEqual(DEFAULT_PREFS);
    expect(() => savePrefs(all, { setItem: () => { throw new Error("blocked"); } })).not.toThrow();
    expect(loadPrefs(null)).toEqual(DEFAULT_PREFS);
  });
});

describe("tab title", () => {
  it("counts the jobs waiting for review", () => {
    expect(pendingReview(jobs([1, "awaiting_review"], [2, "done"], [3, "awaiting_review"]))).toBe(2);
    expect(titleWithBadge("AutoUploadrr", 2)).toBe("(2) AutoUploadrr");
    expect(titleWithBadge("AutoUploadrr", 0)).toBe("AutoUploadrr");
  });
});

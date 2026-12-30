import { describe, expect, it } from "vitest";
import { clampOffset, pageInfo } from "./paging";

describe("pageInfo", () => {
  it("describes the first, a middle and the last page", () => {
    expect(pageInfo(0, 20, 45)).toEqual({ first: 1, last: 20, hasPrev: false, hasNext: true, pages: 3 });
    expect(pageInfo(20, 20, 45)).toEqual({ first: 21, last: 40, hasPrev: true, hasNext: true, pages: 3 });
    expect(pageInfo(40, 5, 45)).toEqual({ first: 41, last: 45, hasPrev: true, hasNext: false, pages: 3 });
  });

  it("handles an exact multiple and an empty list", () => {
    expect(pageInfo(20, 20, 40)).toMatchObject({ last: 40, hasNext: false, pages: 2 });
    expect(pageInfo(0, 0, 0)).toEqual({ first: 0, last: 0, hasPrev: false, hasNext: false, pages: 1 });
  });
});

describe("clampOffset", () => {
  it("keeps a valid offset", () => {
    expect(clampOffset(0, 45)).toBe(0);
    expect(clampOffset(40, 45)).toBe(40);
  });

  it("falls back to the last page that exists after the list shrinks", () => {
    expect(clampOffset(40, 25)).toBe(20);
    expect(clampOffset(20, 20)).toBe(0);
    expect(clampOffset(60, 0)).toBe(60);   // empty result: nothing to clamp to, the caller shows "no results"
  });

  it("never goes negative", () => {
    expect(clampOffset(-5, 10)).toBe(0);
  });
});

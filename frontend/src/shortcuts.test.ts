import { describe, expect, it } from "vitest";
import { isTyping, neighbors, shortcutFor } from "./shortcuts";

const key = (k: string, extra: Partial<{ ctrlKey: boolean; metaKey: boolean; altKey: boolean; target: unknown }> = {}) =>
  ({ key: k, ctrlKey: false, metaKey: false, altKey: false, target: { tagName: "DIV" }, ...extra }) as Parameters<typeof shortcutFor>[0];

describe("isTyping", () => {
  it("is true in fields and editable areas only", () => {
    for (const tagName of ["INPUT", "textarea", "Select"]) expect(isTyping({ tagName })).toBe(true);
    expect(isTyping({ tagName: "DIV", isContentEditable: true })).toBe(true);
    expect(isTyping({ tagName: "BUTTON" })).toBe(false);
    expect(isTyping({ tagName: "DIV" })).toBe(false);
    expect(isTyping(null)).toBe(false);
  });
});

describe("shortcutFor", () => {
  it("approves with Ctrl+Enter or Cmd+Enter, even inside a field", () => {
    expect(shortcutFor(key("Enter", { ctrlKey: true }))).toBe("approve");
    expect(shortcutFor(key("Enter", { metaKey: true, target: { tagName: "TEXTAREA" } }))).toBe("approve");
  });

  it("does not approve with a plain Enter or with Alt in the mix", () => {
    expect(shortcutFor(key("Enter"))).toBeNull();
    expect(shortcutFor(key("Enter", { ctrlKey: true, altKey: true }))).toBeNull();
  });

  it("moves between jobs and opens the help with single keys", () => {
    expect(shortcutFor(key("j"))).toBe("next");
    expect(shortcutFor(key("J"))).toBe("next");
    expect(shortcutFor(key("k"))).toBe("prev");
    expect(shortcutFor(key("?"))).toBe("help");
  });

  it("leaves letters alone while typing", () => {
    for (const k of ["j", "k", "?"]) expect(shortcutFor(key(k, { target: { tagName: "INPUT" } }))).toBeNull();
  });

  it("never steals the browser's own shortcuts", () => {
    expect(shortcutFor(key("j", { ctrlKey: true }))).toBeNull();
    expect(shortcutFor(key("k", { metaKey: true }))).toBeNull();
    expect(shortcutFor(key("j", { altKey: true }))).toBeNull();
  });

  it("ignores other keys", () => {
    expect(shortcutFor(key("a"))).toBeNull();
    expect(shortcutFor(key("Escape"))).toBeNull();
  });
});

describe("neighbors", () => {
  it("finds the ones around the current job", () => {
    expect(neighbors([5, 8, 9], 8)).toEqual({ prev: 5, next: 9, position: 2, total: 3 });
  });

  it("has no previous at the start and no next at the end", () => {
    expect(neighbors([5, 8, 9], 5)).toEqual({ prev: null, next: 8, position: 1, total: 3 });
    expect(neighbors([5, 8, 9], 9)).toEqual({ prev: 8, next: null, position: 3, total: 3 });
  });

  it("copes with a job that is not in the list, or an empty list", () => {
    expect(neighbors([5, 8], 1)).toEqual({ prev: null, next: null, position: 0, total: 2 });
    expect(neighbors([], 1)).toEqual({ prev: null, next: null, position: 0, total: 0 });
  });
});

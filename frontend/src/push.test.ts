import { describe, expect, it } from "vitest";
import { keyToBytes, pushState, subscriptionBody } from "./push";

describe("keyToBytes", () => {
  it("decodes unpadded URL-safe base64", () => {
    expect([...keyToBytes("AQID")]).toEqual([1, 2, 3]);
    expect([...keyToBytes("-_8")]).toEqual([251, 255]);          // - and _ stand for + and /; the missing = is added
  });
});

describe("subscriptionBody", () => {
  it("keeps the endpoint and the two keys", () => {
    const sub = { endpoint: "https://x/y", toJSON: () => ({ endpoint: "https://x/y", keys: { p256dh: "P", auth: "A" }, expirationTime: null }) };
    expect(subscriptionBody(sub)).toEqual({ endpoint: "https://x/y", keys: { p256dh: "P", auth: "A" } });
    expect(subscriptionBody({ endpoint: "e", toJSON: () => ({}) }).keys).toEqual({ p256dh: "", auth: "" });
  });
});

describe("pushState", () => {
  it("tells apart the four situations", () => {
    expect(pushState(false, "default", false)).toBe("unsupported");
    expect(pushState(true, "denied", true)).toBe("blocked");
    expect(pushState(true, "default", false)).toBe("off");
    expect(pushState(true, "granted", false)).toBe("off");
    expect(pushState(true, "granted", true)).toBe("on");
    expect(pushState(true, "default", true)).toBe("off");        // subscribed but permission since withdrawn
  });
});

import { describe, expect, it } from "vitest";
import { COUNTRIES, choosePlatform, countryName, defaultCountry, loadOnlyAvailable, platformParams, saveOnlyAvailable, shownGroups, type Watch } from "./watch";

describe("defaultCountry", () => {
  it("prefers the saved choice, then the browser's region, then Spain", () => {
    expect(defaultCountry("en-US", "FR")).toBe("FR");
    expect(defaultCountry("es-MX", null)).toBe("MX");
    expect(defaultCountry("en-US", null)).toBe("US");
    expect(defaultCountry("ja-JP", null)).toBe("ES");              // not in the list
    expect(defaultCountry("en", null)).toBe("ES");
    expect(defaultCountry(undefined, "ZZ")).toBe("ES");            // a saved value that is not offered is ignored
  });
  it("only offers two-letter codes", () => {
    expect(COUNTRIES.every((c) => /^[A-Z]{2}$/.test(c))).toBe(true);
  });
});

describe("countryName", () => {
  it("names a country in the given language", () => {
    expect(countryName("ES", "en")).toBe("Spain");
    expect(countryName("ES", "es")).toBe("España");
  });
});

describe("shownGroups", () => {
  it("keeps the display order and leaves out empty groups", () => {
    const p = { id: 1, name: "X", logo_url: null, search_url: null };
    const w: Watch = { country: "ES", link: null, available: true, groups: { buy: [p], flatrate: [p], rent: [], free: undefined } };
    expect(shownGroups(w).map(([g]) => g)).toEqual(["flatrate", "buy"]);
  });
});

describe("the platform filter", () => {
  it("builds the query for the server", () => {
    expect(platformParams("ES", true)).toEqual({ country: "ES", only_available: "true" });
    expect(platformParams("MX", false)).toEqual({ country: "MX", only_available: "false" });
    expect(platformParams("ES", true, [8])).toEqual({ country: "ES", only_available: "true", provider_id: "8" });      // one platform
    expect(platformParams("ES", true, [8, 119])).toEqual({ country: "ES", only_available: "true", provider_id: "8,119" });
    expect(platformParams("ES", true, [])).toEqual({ country: "ES", only_available: "true" });
  });
  it("is on by default and remembers being switched off", () => {
    const store: Record<string, string> = {};
    Object.assign(globalThis, { localStorage: { getItem: (k: string) => store[k] ?? null, setItem: (k: string, v: string) => { store[k] = v; } } });
    try {
      expect(loadOnlyAvailable()).toBe(true);
      saveOnlyAvailable(false);
      expect(loadOnlyAvailable()).toBe(false);
      saveOnlyAvailable(true);
      expect(loadOnlyAvailable()).toBe(true);
    } finally {
      Reflect.deleteProperty(globalThis, "localStorage");
    }
  });
});

describe("choosePlatform", () => {
  it("starts from all of them: the first press picks one, the next ones add, and none left is all again", () => {
    expect(choosePlatform([], 8)).toEqual([8]);
    expect(choosePlatform([8], 119)).toEqual([8, 119]);
    expect(choosePlatform([8, 119], 8)).toEqual([119]);
    expect(choosePlatform([119], 119)).toEqual([]);
  });
});

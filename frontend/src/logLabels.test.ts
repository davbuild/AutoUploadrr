import { describe, expect, it } from "vitest";
import { levelLabel, stageLabel } from "./logLabels";

describe("log labels", () => {
  it("names every stage the backend writes", () => {
    const untranslated = ["torrent"];   // the same word in Spanish
    for (const stage of ["queued", "metadata", "prepare", "screenshots", "review", "publish", "duplicates", "torrent", "upload", "seed", "retry"]) {
      if (!untranslated.includes(stage)) expect(stageLabel(stage), stage).not.toBe(stage);
      expect(stageLabel(stage), stage).not.toBe("");
    }
    expect(stageLabel("prepare")).toBe("preparación");
    expect(stageLabel("torrent")).toBe("torrent");
  });

  it("leaves unknown stages readable instead of hiding them", () => {
    expect(stageLabel("something-new")).toBe("something-new");
    expect(stageLabel("")).toBe("");
  });

  it("names the levels", () => {
    expect([levelLabel("info"), levelLabel("warn"), levelLabel("error")]).toEqual(["INFO", "AVISO", "ERROR"]);
    expect(levelLabel("debug")).toBe("DEBUG");
  });
});

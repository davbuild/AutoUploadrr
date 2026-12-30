import { readFileSync, readdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import { EN, SAME } from "./locales/en";
import { placeholders, t } from "./i18n";

describe("t", () => {
  it("keeps the Spanish text in Spanish", () => {
    expect(t("Nuevo job", undefined, "es")).toBe("Nuevo job");
  });
  it("translates to English and falls back to Spanish for what has no translation", () => {
    expect(t("Nuevo job", undefined, "en")).toBe("New job");
    expect(t("Esto no está traducido", undefined, "en")).toBe("Esto no está traducido");
  });
  it("translates server messages that carry a number or a name", () => {
    expect(t("Demasiadas peticiones seguidas. Espera 12 s e inténtalo de nuevo.", undefined, "en")).toBe("Too many requests in a row. Wait 12 s and try again.");
    expect(t("Trackers desconocidos: EMU, NOBS", undefined, "en")).toBe("Unknown trackers: EMU, NOBS");
    expect(t("Demasiadas peticiones seguidas. Espera 12 s e inténtalo de nuevo.", undefined, "es")).toContain("Espera 12 s");
  });
  it("translates the retry messages of the activity log", () => {
    expect(t("FAKE: la subida falló (ConnectError). Reintento 1/2 en 15 s", undefined, "en")).toBe("FAKE: the upload failed (ConnectError). Retry 1/2 in 15 s");
  });
  it("fills in values in both languages and leaves unknown ones visible", () => {
    expect(t("Crear {n} trabajos", { n: 3 }, "es")).toBe("Crear 3 trabajos");
    expect(t("Crear {n} trabajos", { n: 3 }, "en")).toBe("Create 3 jobs");
    expect(t("Hola {who}", {}, "es")).toBe("Hola {who}");
  });
});

describe("the English dictionary", () => {
  it("asks for the same values as the Spanish text", () => {
    for (const [es, en] of Object.entries(EN)) expect(placeholders(en), es).toEqual(placeholders(es));
  });
  it("has no empty or identical translations", () => {
    for (const [es, en] of Object.entries(EN)) {
      expect(en.trim(), es).not.toBe("");
      expect(en, es).not.toBe(es);
    }
  });
});

function sources(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((d) =>
    d.isDirectory() ? sources(join(dir, d.name)) : /\.tsx?$/.test(d.name) && !/\.test\.|test-setup/.test(d.name) && !dir.endsWith("locales") ? [join(dir, d.name)] : []);
}

describe("the translated panel", () => {
  const here = dirname(fileURLToPath(import.meta.url));

  it("has an English text for every t(\"…\") in the source", () => {
    const used = new Set<string>();
    for (const f of sources(here)) {
      for (const m of readFileSync(f, "utf8").matchAll(/[^\w.]t\(\s*("(?:[^"\\\n]|\\.)*")/g)) used.add(JSON.parse(m[1]) as string);
    }
    expect(used.size).toBeGreaterThan(300);
    const same = new Set(SAME);
    expect([...used].filter((k) => !(k in EN) && !same.has(k))).toEqual([]);
  });

  it("does not list a text both as translated and as the same in both languages", () => {
    expect(SAME.filter((k) => k in EN)).toEqual([]);
  });
});

describe("review warnings built by the server", () => {
  it("are translated by pattern", () => {
    expect(t("EMU no admite releases del grupo «YIFY».", undefined, "en")).toBe("EMU does not accept releases from the group “YIFY”.");
    expect(t("EMU exige al menos 3 capturas y este release tiene 1.", undefined, "en")).toBe("EMU requires at least 3 screenshots and this release has 1.");
    expect(t("Faltan episodios en la temporada 2: 4, 7 (hay 8 de 10 emitidos según TMDb).", undefined, "en")).toBe("Missing episodes in season 2: 4, 7.");
    expect(t("1234 caracteres (propia de este tracker)", undefined, "en")).toBe("1234 characters (this tracker's own)");
    expect(t("Esperando revisión: hay avisos sobre el release", undefined, "en")).toBe("Waiting for review");
    expect(t("Subiendo a EMU", undefined, "en")).toBe("Uploading to EMU");
    expect(t("Trabajo creado", undefined, "en")).toBe("Job created");
  });
});

describe("Radarr and Sonarr messages", () => {
  it("are translated by pattern or as a whole text", () => {
    expect(t("Radarr no responde (ConnectError)", undefined, "en")).toBe("Radarr does not answer (ConnectError)");
    expect(t("Sonarr respondió 400: Path is already configured", undefined, "en")).toBe("Sonarr answered 400: Path is already configured");
    expect(t("Radarr no tiene /command (¿la dirección apunta al programa correcto?)", undefined, "en")).toContain("Radarr has no /command");
    expect(t("Radarr rechazó la clave de API", undefined, "en")).toBe("Radarr rejected the API key");
  });
});

describe("renaming with Radarr and Sonarr", () => {
  it("translates what the job log and the errors say", () => {
    expect(t("Renombrado con Radarr: a.mkv → Dune (2021).mkv", undefined, "en")).toBe("Renamed with Radarr: a.mkv → Dune (2021).mkv");
    expect(t("No se subió nada: no se pudo renombrar con Radarr/Sonarr (Radarr tarda demasiado en terminar la tarea)", undefined, "en"))
      .toBe("Nothing was uploaded: renaming with Radarr/Sonarr failed (Radarr tarda demasiado en terminar la tarea)");
    expect(t("Sonarr no pudo terminar la tarea (failed)", undefined, "en")).toBe("Sonarr could not finish the task (failed)");
    expect(t("Añadida a Radarr: Dune", undefined, "en")).toBe("Added to Radarr: Dune");
  });
});

describe("renaming before the upload", () => {
  it("translates the new log and error texts", () => {
    expect(t("Archivo renombrado: a.mkv → Dune (2021).mkv", undefined, "en")).toBe("File renamed: a.mkv → Dune (2021).mkv");
    expect(t("Quitada de Radarr la ficha anterior (la de TMDb 111)", undefined, "en")).toBe("Removed the previous title from Radarr (TMDb 111)");
    expect(t("Radarr tiene desactivado «Renombrar películas» (Ajustes → Gestión de medios): sin eso no renombra nada", undefined, "en")).toContain("Rename películas");
    expect(t("Prueba (dry-run): no se renombra con Sonarr", undefined, "en")).toBe("Dry run: nothing is renamed with Sonarr");
  });
});

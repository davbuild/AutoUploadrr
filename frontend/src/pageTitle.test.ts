import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { setLang } from "./i18n";
import { pageTitle, showPage, showPending } from "./pageTitle";

beforeEach(() => setLang("es"));          // Node reports an English locale

describe("pageTitle", () => {
  it("names the page first", () => {
    expect(pageTitle("/")).toBe("Panel · AutoUploadrr");
    expect(pageTitle("/jobs/new")).toBe("Nuevo job · AutoUploadrr");
    expect(pageTitle("/jobs/12")).toBe("Trabajo · AutoUploadrr");
    expect(pageTitle("/health")).toBe("Salud · AutoUploadrr");
    expect(pageTitle("/somewhere/else")).toBe("AutoUploadrr");
  });
});

describe("the tab title", () => {
  afterEach(() => { Reflect.deleteProperty(globalThis, "document"); });

  it("keeps the review counter when the page changes, and the page name when the counter changes", () => {
    const doc = { title: "" };
    Object.assign(globalThis, { document: doc });
    showPage("/settings");
    expect(doc.title).toBe("Ajustes · AutoUploadrr");
    showPending(2);
    expect(doc.title).toBe("(2) Ajustes · AutoUploadrr");
    showPage("/users");
    expect(doc.title).toBe("(2) Usuarios · AutoUploadrr");
    showPending(0);
    expect(doc.title).toBe("Usuarios · AutoUploadrr");
  });
});

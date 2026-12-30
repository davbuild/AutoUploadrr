import { afterEach, describe, expect, it } from "vitest";
import { detail } from "./api";
import { setLang } from "./i18n";
import { validationDetail, validationSentence } from "./locales/validation";

// One sentence per branch of describe() in backend/app/errors.py.
const CASES: [string, string][] = [
  ["«origen»: es obligatorio", "«source»: is required"],
  ["«contraseña»: debe tener al menos 10 caracteres", "«password»: must have at least 10 characters"],
  ["«nombre»: no puede tener más de 60 caracteres", "«name»: cannot have more than 60 characters"],
  ["«trackers»: necesita al menos 1 elemento(s)", "«trackers»: needs at least 1 item(s)"],
  ["«URLs»: admite como mucho 5 elemento(s)", "«URLs»: allows at most 5 item(s)"],
  ["«días»: debe ser como mínimo 1", "«days»: must be at least 1"],
  ["«límite»: debe ser como máximo 200", "«limit»: must be at most 200"],
  ["«cantidad»: debe ser mayor que 0", "«count»: must be greater than 0"],
  ["«cantidad»: debe ser menor que 9", "«count»: must be less than 9"],
  ["«código»: no tiene un formato válido", "«code»: does not have a valid format"],
  ["«tipo»: valor no permitido (admitidos: 'movie', 'tv')", "«type»: value not allowed (allowed: 'movie', 'tv')"],
  ["«tipo»: valor no permitido", "«type»: value not allowed"],
  ["«cantidad»: debe ser un número entero", "«count»: must be a whole number"],
  ["«cantidad»: debe ser un número", "«count»: must be a number"],
  ["«rol»: debe ser verdadero o falso", "«role»: must be true or false"],
  ["«nombre»: debe ser texto", "«name»: must be text"],
  ["«dato»: debe ser un objeto", "«data»: must be an object"],
  ["«lista»: debe ser una lista", "«list»: must be a list"],
  ["«campo_raro»: campo desconocido", "«campo_raro»: unknown field"],
  ["«correo»: no es una dirección de correo válida", "«email»: is not a valid email address"],
  ["El cuerpo no es un JSON válido", "The body is not valid JSON"],
];

describe("validation sentences", () => {
  it.each(CASES)("%s", (es, en) => expect(validationSentence(es)).toBe(en));

  it("leaves other texts alone", () => {
    expect(validationSentence("No existe ese trabajo")).toBeUndefined();
    expect(validationSentence("«x»: algo que no conocemos")).toBeUndefined();
  });

  it("translates a joined list and runs the others through the fallback", () => {
    expect(validationDetail("«correo»: es obligatorio. «contraseña»: es obligatorio", (s) => s))
      .toBe("«email»: is required. «password»: is required");
    expect(validationDetail("«nombre»: es obligatorio. Texto de la app", (s) => `[${s}]`)).toBe("«name»: is required. [Texto de la app]");
    expect(validationDetail("Texto de la app", (s) => s)).toBeUndefined();
  });
});

describe("detail with a validation error", () => {
  afterEach(() => setLang("es"));

  it("is English when the panel is in English and Spanish otherwise", () => {
    const body = { detail: "«correo»: es obligatorio. «contraseña»: debe tener al menos 10 caracteres" };
    setLang("en");
    expect(detail(body, "x")).toBe("«email»: is required. «password»: must have at least 10 characters");
    setLang("es");
    expect(detail(body, "x")).toBe(body.detail);
  });
});

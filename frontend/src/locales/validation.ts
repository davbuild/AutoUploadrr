// The server's validation errors (backend/app/errors.py) are Spanish sentences «field»: what is wrong, joined with ". ".
// They carry a field name and numbers, so they are translated sentence by sentence here, not looked up as a whole text.

/** The field names the server shows as a person would say them (FIELDS in errors.py); an unlisted one is the API's own name. */
const FIELDS: Record<string, string> = {
  correo: "email", "contraseña": "password", "contraseña nueva": "new password", "contraseña actual": "current password",
  "código": "code", nombre: "name", origen: "source", trackers: "trackers", "URL base": "base URL", "API key": "API key",
  "URL de announce": "announce URL", "descripción": "description", descripciones: "descriptions", "id de TMDb": "TMDb id",
  tipo: "type", cantidad: "count", URLs: "URLs", lista: "list", contenido: "content", "días": "days", prioridad: "priority",
  rol: "role", instantes: "times", "búsqueda": "search", capturas: "screenshots", "ancho de las capturas": "screenshot width",
  "espacio libre mínimo": "minimum free space", "copias que se conservan": "backups kept", reintentos: "retries",
  "espera entre reintentos": "wait between retries",
  "subidas a la vez": "simultaneous uploads",
  "categoría de importación": "import category", "días de historial": "history days",
  "similitud de duplicados": "duplicate similarity", "tolerancia de tamaño": "size tolerance", "límite": "limit",
  desplazamiento: "offset", dato: "data",
};

const TYPES: Record<string, string> = { texto: "text", "un objeto": "an object", "una lista": "a list" };
const BOUNDS: Record<string, string> = { "como mínimo": "at least", "como máximo": "at most", "mayor que": "greater than", "menor que": "less than" };

// Each rule: the Spanish text after «field»: and a builder for its English.
const RULES: [RegExp, (m: RegExpExecArray) => string][] = [
  [/^es obligatorio$/, () => "is required"],
  [/^debe tener al menos (\d+) caracteres$/, (m) => `must have at least ${m[1]} characters`],
  [/^no puede tener más de (\d+) caracteres$/, (m) => `cannot have more than ${m[1]} characters`],
  [/^necesita al menos (\d+) elemento\(s\)$/, (m) => `needs at least ${m[1]} item(s)`],
  [/^admite como mucho (\d+) elemento\(s\)$/, (m) => `allows at most ${m[1]} item(s)`],
  [/^debe ser (como mínimo|como máximo|mayor que|menor que) (.+)$/, (m) => `must be ${BOUNDS[m[1]]} ${m[2]}`],
  [/^no tiene un formato válido$/, () => "does not have a valid format"],
  [/^valor no permitido(?: \(admitidos: (.+)\))?$/, (m) => "value not allowed" + (m[1] ? ` (allowed: ${m[1]})` : "")],
  [/^debe ser un número entero$/, () => "must be a whole number"],
  [/^debe ser un número$/, () => "must be a number"],
  [/^debe ser verdadero o falso$/, () => "must be true or false"],
  [/^debe ser (texto|un objeto|una lista)$/, (m) => `must be ${TYPES[m[1]]}`],
  [/^campo desconocido$/, () => "unknown field"],
  [/^no es una dirección de correo válida$/, () => "is not a valid email address"],
];

const FIELD_SENTENCE = /^«([^»]+)»: (.+)$/;

/** One server sentence in English, or undefined when it is not a validation sentence. */
export function validationSentence(es: string): string | undefined {
  if (es === "El cuerpo no es un JSON válido") return "The body is not valid JSON";
  const m = FIELD_SENTENCE.exec(es);
  if (!m) return undefined;
  for (const [rule, english] of RULES) {
    const r = rule.exec(m[2]);
    if (r) return `«${FIELDS[m[1]] ?? m[1]}»: ${english(r)}`;
  }
  return undefined;
}

/** A whole validation `detail` (sentences joined with ". ") in English, or undefined when no sentence of it is one.
 *  `other` translates a sentence that is not a validation one (a message the app wrote inside a validator). */
export function validationDetail(es: string, other: (sentence: string) => string): string | undefined {
  let found = false;
  const out = es.split(". ").map((s) => {
    const en = validationSentence(s);
    if (en !== undefined) found = true;
    return en ?? other(s);
  });
  return found ? out.join(". ") : undefined;
}

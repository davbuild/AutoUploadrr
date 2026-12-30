import { youtubeId } from "./youtube";

/** A new text with the part of it that should end up selected (so typing replaces the placeholder text). */
export interface Edit { value: string; start: number; end: number }

export function replaceRange(value: string, start: number, end: number, text: string, selectFrom = text.length, selectTo = text.length): Edit {
  return { value: value.slice(0, start) + text + value.slice(end), start: start + selectFrom, end: start + selectTo };
}

/** Wraps the selection in a tag; with nothing selected it writes ``fallback`` between the tags and selects it. */
export function wrap(value: string, start: number, end: number, open: string, close: string, fallback = ""): Edit {
  const chosen = value.slice(start, end) || fallback;
  return replaceRange(value, start, end, open + chosen + close, open.length, open.length + chosen.length);
}

const isHttp = (s: string) => /^https?:\/\/\S+$/i.test(s.trim());

/** [url=address]text[/url]: the selection is the address when it looks like one, otherwise the text. */
export function link(value: string, start: number, end: number): Edit {
  const chosen = value.slice(start, end);
  if (isHttp(chosen)) return replaceRange(value, start, end, `[url=${chosen.trim()}]texto[/url]`, chosen.trim().length + 6, chosen.trim().length + 11);
  return wrap(value, start, end, "[url=https://]", "[/url]", "texto");
}

/** [youtube]id[/youtube]: accepts a pasted address and keeps only the video id. */
export function youtube(value: string, start: number, end: number): Edit {
  const chosen = value.slice(start, end);
  const id = youtubeId(chosen) ?? (chosen.trim() || "ID_DEL_VIDEO");
  return replaceRange(value, start, end, `[youtube]${id}[/youtube]`, "[youtube]".length, "[youtube]".length + id.length);
}

export function list(value: string, start: number, end: number): Edit {
  const lines = value.slice(start, end).split("\n").map((l) => l.trim()).filter(Boolean);
  const items = (lines.length ? lines : ["elemento"]).map((l) => `[*]${l}`).join("\n");
  return replaceRange(value, start, end, `[list]\n${items}\n[/list]`);
}

export interface Tool { id: string; label: string; title: string; apply: (v: string, s: number, e: number) => Edit }

/** The formatting buttons, in the order they appear. ``title`` and ``label`` are Spanish texts; the editor translates them. */
export const TOOLS: Tool[] = [
  { id: "b", label: "B", title: "Negrita", apply: (v, s, e) => wrap(v, s, e, "[b]", "[/b]", "texto") },
  { id: "i", label: "I", title: "Cursiva", apply: (v, s, e) => wrap(v, s, e, "[i]", "[/i]", "texto") },
  { id: "u", label: "U", title: "Subrayado", apply: (v, s, e) => wrap(v, s, e, "[u]", "[/u]", "texto") },
  { id: "s", label: "S", title: "Tachado", apply: (v, s, e) => wrap(v, s, e, "[s]", "[/s]", "texto") },
  { id: "center", label: "Centrar", title: "Centrar el texto o el bloque", apply: (v, s, e) => wrap(v, s, e, "[center]", "[/center]", "texto") },
  { id: "url", label: "Enlace", title: "Enlace (selecciona el texto o pega la dirección)", apply: link },
  { id: "img", label: "Imagen", title: "Imagen (la dirección de la imagen)", apply: (v, s, e) => wrap(v, s, e, "[img]", "[/img]", "https://") },
  { id: "youtube", label: "YouTube", title: "Vídeo de YouTube (el id o la dirección del vídeo)", apply: youtube },
  { id: "quote", label: "Cita", title: "Cita", apply: (v, s, e) => wrap(v, s, e, "[quote]", "[/quote]", "texto") },
  { id: "spoiler", label: "Spoiler", title: "Texto oculto", apply: (v, s, e) => wrap(v, s, e, "[spoiler]", "[/spoiler]", "texto") },
  { id: "list", label: "Lista", title: "Lista (una línea por elemento)", apply: list },
];

/** Ctrl/Cmd + key shortcuts for the editor. */
export const SHORTCUT: Record<string, string> = { b: "b", i: "i", u: "u" };

/** Example values for the placeholders, so a template can be previewed without a release. */
const SAMPLE: Record<string, string> = {
  title: "Título de ejemplo", year: "2025", name: "Titulo.de.ejemplo.2025.1080p.WEB-DL.H.264-GRUPO", overview: "Aquí va la sinopsis que llega de TMDb.",
  tagline: "El lema de la película", trailer: "[center][youtube]SbP_OKg3rFs[/youtube][/center]",
  screenshots: "[center]\n[i](las capturas del release)[/i]\n[/center]", poster: "[center][i](la carátula)[/i][/center]", poster_url: "https://ejemplo.org/caratula.jpg",
  resolution: "1080p", source: "WEB-DL", release_type: "WEB-DL", video_codec: "H.264", audio_codec: "DDP", audio_channels: "5.1", group: "GRUPO",
  season: "1", episode: "2", tmdb_id: "603", tmdb_url: "https://www.themoviedb.org/movie/603", imdb_id: "tt0133093", imdb_url: "https://www.imdb.com/title/tt0133093/",
};

/** The template with every known {name} filled with an example; unknown ones stay as typed. Empty lines left by empty values are not simulated. */
export function sampleFill(template: string): string {
  return template.replace(/\{(\w+)\}/g, (all, name: string) => SAMPLE[name] ?? all);
}

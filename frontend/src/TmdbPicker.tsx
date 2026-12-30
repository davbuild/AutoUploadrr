import { useState } from "react";
import { api } from "./api";
import { ErrorNote } from "./components";
import { parseTmdb, type TmdbKind } from "./tmdb";
import { t } from "./i18n";
import "./styles/panels.css";

interface Candidate { id: number; kind: TmdbKind; title: string; year: number | null; overview: string; poster_url: string | null }

/** The TMDb title picked up front; `label` is what to show for it (the title when it came from a search, the id when it was pasted). */
export interface TmdbChoice { tmdb_id: number; kind: TmdbKind; label: string }

/** Lets the user fix the TMDb title when creating a job, so the file name is never guessed wrongly: search by title, or paste an id / URL. */
export default function TmdbPicker({ value, onChange }: { value: TmdbChoice | null; onChange: (choice: TmdbChoice | null) => void }) {
  const [query, setQuery] = useState("");
  const [text, setText] = useState("");
  const [kind, setKind] = useState<TmdbKind>("movie");
  const [results, setResults] = useState<Candidate[] | null>(null);
  const [searching, setSearching] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function search() {
    const q = query.trim();
    if (q.length < 2) {
      setError(t("Escribe al menos 2 letras para buscar."));
      return;
    }
    setSearching(true);
    setError(null);
    try {
      setResults(await api<Candidate[]>(`/tmdb/search?${new URLSearchParams({ q })}`));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSearching(false);
    }
  }

  function pick(c: Candidate) {
    onChange({ tmdb_id: c.id, kind: c.kind, label: `${c.title}${c.year ? ` (${c.year})` : ""}` });
    setResults(null);
    setError(null);
  }

  function applyPasted() {
    const parsed = parseTmdb(text, kind);
    if (!parsed) {
      setError(t("Pega un ID numérico o una URL como https://www.themoviedb.org/movie/10378"));
      return;
    }
    onChange({ tmdb_id: parsed.id, kind: parsed.kind, label: `TMDb ${parsed.id}` });
    setText("");
    setError(null);
  }

  return (
    <details className="tmdbfix" open={!!value}>
      <summary>{value ? t("TMDb elegido: {title}", { title: value.label }) : t("Elegir la ficha de TMDb ahora (opcional)")}</summary>
      <p className="muted small">{t("Si no eliges nada, se busca por el nombre del archivo. Elegirla aquí evita corregirla después en la revisión.")}</p>
      {value && <button type="button" className="ghost" onClick={() => onChange(null)}>{t("Quitar la elección")}</button>}

      <div className="tmdbrow">
        <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder={t("Buscar por título en TMDb")}
               aria-label={t("Buscar por título en TMDb")} onKeyDown={(e) => e.key === "Enter" && (e.preventDefault(), void search())} />
        <button type="button" className="ghost" disabled={searching || query.trim().length < 2} onClick={() => void search()}>
          {searching ? t("Buscando…") : "Buscar"}
        </button>
      </div>

      {results && (
        results.length === 0 ? (
          <p className="muted small">{t("Sin resultados. Prueba con otro título o con el nombre original.")}</p>
        ) : (
          <ul className="candidates" aria-label={t("Resultados de TMDb")}>
            {results.map((c) => (
              <li key={`${c.kind}-${c.id}`}>
                {c.poster_url ? <img src={c.poster_url} alt="" loading="lazy" referrerPolicy="no-referrer" /> : <div className="nocover" aria-hidden="true">▶</div>}
                <div className="info">
                  <strong>{c.title}</strong> <span className="muted">{c.year ?? "s. f."}</span>
                  <span className="tag">{c.kind === "tv" ? "Serie" : t("Película")}</span>
                  {c.overview && <p className="small muted">{c.overview}</p>}
                </div>
                <button type="button" className="ghost" onClick={() => pick(c)}>{t("Usar")}</button>
              </li>
            ))}
          </ul>
        )
      )}

      <div className="tmdbrow">
        <input value={text} onChange={(e) => setText(e.target.value)} placeholder={t("ID o URL de TMDb")}
               aria-label={t("ID o URL de TMDb")} onKeyDown={(e) => e.key === "Enter" && (e.preventDefault(), applyPasted())} />
        <select value={kind} onChange={(e) => setKind(e.target.value as TmdbKind)} aria-label={t("Tipo (si pegas solo el ID)")} className="pnl-w-auto">
          <option value="movie">{t("Película")}</option>
          <option value="tv">{t("Serie")}</option>
        </select>
        <button type="button" className="ghost" disabled={!text.trim()} onClick={applyPasted}>Aplicar</button>
      </div>
      <ErrorNote error={error} />
    </details>
  );
}

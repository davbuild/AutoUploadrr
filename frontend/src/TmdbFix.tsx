import { useState } from "react";
import { api, type Job } from "./api";
import { ErrorNote } from "./components";
import { parseTmdb, type TmdbKind } from "./tmdb";
import { t } from "./i18n";
import "./styles/panels.css";

interface TvdbHit { tvdb_id: number; tmdb_id: number | null; title: string; year: number | null; overview: string; poster_url: string | null }
interface Candidate { id: number; kind: TmdbKind; title: string; year: number | null; overview: string; poster_url: string | null }

/** Shows the current TMDb match and lets the user correct it: search by title, or paste an id / TMDb URL. */
export default function TmdbFix({ job, onFixed }: { job: Job; onFixed: (j: Job) => void }) {
  const meta = job.release!.meta;
  const [text, setText] = useState("");
  const [kind, setKind] = useState<TmdbKind>(meta.kind === "tv" ? "tv" : "movie");
  const [query, setQuery] = useState(meta.title);
  const [results, setResults] = useState<Candidate[] | null>(null);
  const [tvdbHits, setTvdbHits] = useState<TvdbHit[]>([]);
  const [busy, setBusy] = useState(false);
  const [searching, setSearching] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function choose(id: number, k: TmdbKind) {
    setBusy(true);
    setError(null);
    try {
      onFixed(await api<Job>(`/jobs/${job.id}/tmdb`, { method: "POST", json: { tmdb_id: id, kind: k } }));
      setText("");
      setResults(null);
      setTvdbHits([]);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  function applyPasted() {
    const parsed = parseTmdb(text, kind);
    if (!parsed) {
      setError(t("Pega un ID numérico o una URL como https://www.themoviedb.org/movie/10378"));
      return;
    }
    void choose(parsed.id, parsed.kind);
  }

  async function search() {
    const q = query.trim();
    if (q.length < 2) {
      setError(t("Escribe al menos 2 letras para buscar."));
      return;
    }
    setSearching(true);
    setError(null);
    try {
      const params = new URLSearchParams({ q });
      const tvdb = api<TvdbHit[]>(`/arr/series/search?${params}`).catch(() => [] as TvdbHit[]);          // Sonarr not set up or down: only TMDb answers
      setResults(await api<Candidate[]>(`/tmdb/search?${params}`));
      setTvdbHits(await tvdb);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSearching(false);
    }
  }

  return (
    <div className="tmdbfix">
      {meta.tmdb_id ? (
        <p className="small pnl-m0">
          <span className="tag ok pnl-ml0">{t("TMDb")} {meta.tmdb_id}</span>{" "}
          <span className="muted">{meta.title}{meta.year ? ` (${meta.year})` : ""}. ¿No es esta? Búscala abajo.</span>
        </p>
      ) : (
        <p className="error small" role="alert">
          {t("Sin coincidencia en TMDb. Búscala por título aquí abajo, o pega su ID o URL de themoviedb.org.")}
        </p>
      )}

      <div className="tmdbrow">
        <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder={t("Buscar por título en TMDb")}
               aria-label={t("Buscar por título en TMDb")} onKeyDown={(e) => e.key === "Enter" && (e.preventDefault(), void search())} />
        <button type="button" className="ghost" disabled={searching || query.trim().length < 2} onClick={() => void search()}>
          {searching ? t("Buscando…") : "Buscar"}
        </button>
      </div>

      {results && (
        results.length === 0 ? (
          <p className="muted small pnl-m0">{t("Sin resultados. Prueba con otro título o con el nombre original.")}</p>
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
                <button type="button" className="ghost" disabled={busy} onClick={() => void choose(c.id, c.kind)}>{t("Usar")}</button>
              </li>
            ))}
          </ul>
        )
      )}

      {results && tvdbHits.length > 0 && (
        <>
          <p className="muted small pnl-m0">{t("Series en TVDB (por Sonarr)")}</p>
          <ul className="candidates" aria-label={t("Resultados de TVDB")}>
            {tvdbHits.map((c) => (
              <li key={c.tvdb_id}>
                {c.poster_url ? <img src={c.poster_url} alt="" loading="lazy" referrerPolicy="no-referrer" /> : <div className="nocover" aria-hidden="true">▶</div>}
                <div className="info">
                  <strong>{c.title}</strong> <span className="muted">{c.year ?? "s. f."}</span>
                  <span className="tag">TVDB {c.tvdb_id}</span>
                  {c.overview && <p className="small muted">{c.overview}</p>}
                </div>
                <button type="button" className="ghost" disabled={busy || !c.tmdb_id}
                        title={c.tmdb_id ? undefined : t("TVDB no tiene el ID de TMDb de esta serie")}
                        onClick={() => c.tmdb_id && void choose(c.tmdb_id, "tv")}>{t("Usar")}</button>
              </li>
            ))}
          </ul>
        </>
      )}

      <details>
        <summary className="small">{t("Pegar un ID o una URL de TMDb")}</summary>
        <div className="tmdbrow pnl-mt8">
          <input value={text} onChange={(e) => setText(e.target.value)} placeholder={t("ID o URL de TMDb")}
                 aria-label={t("ID o URL de TMDb")} onKeyDown={(e) => e.key === "Enter" && (e.preventDefault(), applyPasted())} />
          <select value={kind} onChange={(e) => setKind(e.target.value as TmdbKind)} aria-label={t("Tipo (si pegas solo el ID)")} className="pnl-w-auto">
            <option value="movie">{t("Película")}</option>
            <option value="tv">{t("Serie")}</option>
          </select>
          <button type="button" className="ghost" disabled={busy || !text.trim()} onClick={applyPasted}>{busy ? t("Aplicando…") : "Aplicar"}</button>
        </div>
      </details>
      <ErrorNote error={error} />
    </div>
  );
}

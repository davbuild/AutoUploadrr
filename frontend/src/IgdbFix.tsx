import { useState } from "react";
import { api, type Job } from "./api";
import { ErrorNote } from "./components";
import { t } from "./i18n";
import "./styles/panels.css";

interface Candidate { id: number; title: string; year: number | null; overview: string; poster_url: string | null; platforms: string[] }

/** An IGDB game id from a bare number or an igdb.com link; links carry a slug, not an id, so only numbers are accepted. */
export function parseIgdbId(text: string): number | null {
  const n = Number(text.trim());
  return Number.isInteger(n) && n > 0 ? n : null;
}

/** Shows the current IGDB match of a game and lets the user correct it: search by title, or paste the numeric id. */
export default function IgdbFix({ job, onFixed }: { job: Job; onFixed: (j: Job) => void }) {
  const meta = job.release!.meta;
  const [text, setText] = useState("");
  const [query, setQuery] = useState(meta.title);
  const [results, setResults] = useState<Candidate[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [searching, setSearching] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function choose(id: number) {
    setBusy(true);
    setError(null);
    try {
      onFixed(await api<Job>(`/jobs/${job.id}/igdb`, { method: "POST", json: { igdb_id: id } }));
      setText("");
      setResults(null);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  function applyPasted() {
    const id = parseIgdbId(text);
    if (!id) {
      setError(t("Pega el ID numérico de IGDB."));
      return;
    }
    void choose(id);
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
      setResults(await api<Candidate[]>(`/igdb/search?${new URLSearchParams({ q })}`));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSearching(false);
    }
  }

  return (
    <div className="tmdbfix">
      {meta.igdb_id ? (
        <p className="small pnl-m0">
          <span className="tag ok pnl-ml0">IGDB {meta.igdb_id}</span>{" "}
          <span className="muted">{meta.title}{meta.year ? ` (${meta.year})` : ""}{meta.platform ? ` · ${meta.platform}` : ""}. ¿No es este? Búscalo abajo.</span>
        </p>
      ) : (
        <p className="error small" role="alert">
          {t("Sin coincidencia en IGDB. Búscalo por título aquí abajo o pega su ID.")}
        </p>
      )}

      <div className="tmdbrow">
        <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder={t("Buscar por título en IGDB")}
               aria-label={t("Buscar por título en IGDB")} onKeyDown={(e) => e.key === "Enter" && (e.preventDefault(), void search())} />
        <button type="button" className="ghost" disabled={searching || query.trim().length < 2} onClick={() => void search()}>
          {searching ? t("Buscando…") : "Buscar"}
        </button>
      </div>

      {results && (
        results.length === 0 ? (
          <p className="muted small pnl-m0">{t("Sin resultados. Prueba con otro título o con el nombre original.")}</p>
        ) : (
          <ul className="candidates" aria-label={t("Resultados de IGDB")}>
            {results.map((c) => (
              <li key={c.id}>
                {c.poster_url ? <img src={c.poster_url} alt="" loading="lazy" referrerPolicy="no-referrer" /> : <div className="nocover" aria-hidden="true">▶</div>}
                <div className="info">
                  <strong>{c.title}</strong> <span className="muted">{c.year ?? "s. f."}</span>
                  {c.platforms.map((p) => <span className="tag" key={p}>{p}</span>)}
                  {c.overview && <p className="small muted">{c.overview}</p>}
                </div>
                <button type="button" className="ghost" disabled={busy} onClick={() => void choose(c.id)}>{t("Usar")}</button>
              </li>
            ))}
          </ul>
        )
      )}

      <details>
        <summary className="small">{t("Pegar un ID de IGDB")}</summary>
        <div className="tmdbrow pnl-mt8">
          <input value={text} onChange={(e) => setText(e.target.value)} placeholder={t("ID de IGDB")}
                 aria-label={t("ID de IGDB")} onKeyDown={(e) => e.key === "Enter" && (e.preventDefault(), applyPasted())} />
          <button type="button" className="ghost" disabled={busy || !text.trim()} onClick={applyPasted}>{busy ? t("Aplicando…") : "Aplicar"}</button>
        </div>
      </details>
      <ErrorNote error={error} />
    </div>
  );
}

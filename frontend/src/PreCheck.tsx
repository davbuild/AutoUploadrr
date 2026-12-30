import { useState } from "react";
import { api } from "./api";
import { ErrorNote } from "./components";
import { fmtSize } from "./sources";
import { describeLookup, overall, verdictOf, type TrackerLookup } from "./precheck";
import { parseTmdb, type TmdbKind } from "./tmdb";
import { t } from "./i18n";
import "./styles/panels.css";

interface Candidate { id: number; kind: TmdbKind; title: string; year: number | null; poster_url: string | null }

/** Ask the chosen trackers whether they already have a title, before preparing anything. */
export default function PreCheck({ trackers }: { trackers: string[] }) {
  const [query, setQuery] = useState("");
  const [pasted, setPasted] = useState("");
  const [season, setSeason] = useState("");
  const [candidates, setCandidates] = useState<Candidate[] | null>(null);
  const [rows, setRows] = useState<TrackerLookup[] | null>(null);
  const [checking, setChecking] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function search() {
    if (query.trim().length < 2) return setError(t("Escribe al menos 2 letras para buscar."));
    setBusy(true); setError(null); setRows(null);
    try { setCandidates(await api<Candidate[]>(`/tmdb/search?${new URLSearchParams({ q: query.trim() })}`)); }
    catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function check(id: number, kind: TmdbKind, label: string) {
    if (trackers.length === 0) return setError(t("Marca primero los trackers de destino."));
    setBusy(true); setError(null); setChecking(label);
    try {
      const body = { tmdb_id: id, kind, trackers, ...(kind === "tv" && season.trim() ? { season: Number(season) } : {}) };
      setRows(await api<TrackerLookup[]>("/duplicates/lookup", { method: "POST", json: body }));
    } catch (e) { setError((e as Error).message); setRows(null); }
    finally { setBusy(false); }
  }

  function checkPasted() {
    const parsed = parseTmdb(pasted, "movie");
    if (!parsed) return setError(t("Pega un ID numérico o una URL como https://www.themoviedb.org/movie/10378"));
    void check(parsed.id, parsed.kind, `TMDb ${parsed.id}`);
  }

  const summary = rows ? overall(rows) : null;

  return (
    <details className="precheck">
      <summary>{t("¿Ya está en los trackers? Comprobar antes de preparar")}</summary>
      <div className="precheck-body">
        <p className="hint pnl-m0">{t("Busca la película o serie y se pregunta a los trackers marcados abajo si ya tienen algún release. No sube nada.")}</p>
        <div className="tmdbrow">
          <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder={t("Título en TMDb")} aria-label={t("Título a comprobar")} spellCheck={false}
                 onKeyDown={(e) => e.key === "Enter" && (e.preventDefault(), void search())} />
          <input value={season} onChange={(e) => setSeason(e.target.value.replace(/\D/g, ""))} placeholder={t("Temporada (series)")} aria-label={t("Temporada, solo para series")} inputMode="numeric" className="pnl-maxw160"
                 onKeyDown={(e) => e.key === "Enter" && (e.preventDefault(), void search())} />
          <button type="button" className="ghost" disabled={busy} onClick={() => void search()}>{busy && !checking ? t("Buscando…") : "Buscar"}</button>
        </div>
        <div className="tmdbrow">
          <input value={pasted} onChange={(e) => setPasted(e.target.value)} placeholder={t("…o pega el ID o la URL de TMDb")} aria-label={t("ID o URL de TMDb")} spellCheck={false}
                 onKeyDown={(e) => e.key === "Enter" && (e.preventDefault(), checkPasted())} />
          <button type="button" className="ghost" disabled={busy || !pasted.trim()} onClick={checkPasted}>{t("Comprobar")}</button>
        </div>
        <ErrorNote error={error} />
        {candidates && candidates.length === 0 && <p className="muted small">{t("TMDb no encontró nada con ese título.")}</p>}
        {candidates && candidates.length > 0 && (
          <ul className="candidates">
            {candidates.slice(0, 6).map((c) => (
              <li key={`${c.kind}-${c.id}`}>
                {c.poster_url ? <img src={c.poster_url} alt="" loading="lazy" referrerPolicy="no-referrer" /> : <span className="nocover">▶</span>}
                <div className="info"><strong>{c.title}</strong> <span className="muted small">{c.year ?? "s/f"} · {c.kind === "tv" ? "serie" : t("película")} · TMDb {c.id}</span></div>
                <button type="button" className="ghost" disabled={busy} onClick={() => void check(c.id, c.kind, c.title)}>{t("Comprobar")}</button>
              </li>
            ))}
          </ul>
        )}
        {rows && summary && (
          <div aria-live="polite">
            <p className={`${summary.tone === "ok" ? "ok" : summary.tone === "bad" ? "error" : "small"} pnl-my4`} role="status"><strong>{checking}</strong>: {summary.text}</p>
            <ul className="lookup">
              {rows.map((r) => (
                <li key={r.tracker} className={`v-${verdictOf(r)}`}>
                  <strong>{r.tracker}</strong> <span>{describeLookup(r)}</span>
                  {r.items.length > 0 && (
                    <ul className="small">
                      {r.items.slice(0, 5).map((i, n) => (
                        <li key={n} className="wrap">
                          {i.link ? <a href={i.link} target="_blank" rel="noreferrer noopener">{i.name}</a> : i.name} <span className="muted">· {fmtSize(i.size)}{i.seeders != null ? ` · ${i.seeders} semillas` : ""}</span>
                        </li>
                      ))}
                      {r.total > 5 && <li className="muted">…y {r.total - 5} más</li>}
                    </ul>
                  )}
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </details>
  );
}

import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, type Job } from "../api";
import { ErrorNote, Skeleton, fmtDate } from "../components";
import { getLang, t, useLang } from "../i18n";
import { COUNTRIES, GROUP_LABELS, choosePlatform, countryName, loadCountry, saveCountry, shownGroups, type Watch } from "../watch";
import { TrackerIcon } from "../TrackerIcon";
import { madeHere } from "../trackerMatch";
import "../styles/account.css";

interface Upload { job_id: number; name: string; title: string | null; kind: "movie" | "tv" | "game"; tmdb_id: number | null; season: number | null; episode: number | null; url: string | null; at: string | null }
interface Row {
  key: string; kind: "movie" | "tv" | "game"; tmdb_id: number | null; igdb_id?: number | null; platform?: string; pack?: boolean; season: number | null; title: string; year: number | null; path: string | null;
  episodes: { have: number; total: number } | null; uploaded: Upload | null;
}
interface Found { name: string; link: string | null }
interface Lookup { tracker: string; items: Found[]; total: number; error: string | null }
interface MineItem { name: string; kind: "movie" | "tv"; tmdb_id: number | null; season: number | null; episode: number | null; link: string | null; at: string | null }
interface Req { id: number; name: string; kind: "movie" | "tv"; tmdb_id: number | null; season: number | null; bounty: number; claimed: boolean; comment: string; link: string | null; at: string | null }
interface Platform { id: number; name: string; logo_url: string | null }
interface Requests { items: Req[]; error: string | null }
interface Mine { configured: boolean; items: MineItem[]; error: string | null }

type Check = { total: number; first: Found | null } | { error: string };

const CHECK_AT_ONCE = 25;                                   // the tracker is asked one title at a time: do not hammer it
/** A request's comment is BBCode: show just its text. */
const plainComment = (s: string) => s.replace(/\[\/?[a-z*]+(?:=[^\]]*)?\]/gi, "").replace(/[ \t]+/g, " ").replace(/\n{3,}/g, "\n\n").trim();
const wait =(ms: number) => new Promise((r) => setTimeout(r, ms));
const onTracker = (c: Check | undefined) => !!c && "total" in c && c.total > 0;

/** A requested title's poster and the platforms that carry it in the viewer's country, each a search of the title there.
 *  Asked to TMDb only once the request is opened. */
function RequestPlatforms({ tmdbId, kind, title }: { tmdbId: number; kind: "movie" | "tv"; title: string }) {
  const [country] = useState(loadCountry);
  const [watch, setWatch] = useState<Watch | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api<Watch>(`/tmdb/watch?${new URLSearchParams({ id: String(tmdbId), kind, country, title })}`).then(setWatch).catch((e) => setError((e as Error).message));
  }, [tmdbId, kind, country, title]);
  const groups = watch ? shownGroups(watch) : [];
  return (
    <div className="acc-req-watch">
      {watch?.poster_url && <img className="acc-req-poster" src={watch.poster_url} alt="" loading="lazy" referrerPolicy="no-referrer" />}
      <div className="acc-req-where">
        <strong className="small">{t("Disponible en")} ({countryName(country, getLang())})</strong>
        {error && <p className="muted small">{error}</p>}
        {!error && !watch && <p className="muted small">{t("Buscando…")}</p>}
        {watch && groups.length === 0 && <p className="muted small">{t("Ninguna plataforma la ofrece en este país.")}</p>}
        {groups.map(([group, providers]) => (
          <div key={group} className="watchgroup">
            <span className="small muted">{t(GROUP_LABELS[group])}</span>
            <div className="chips">
              {providers.map((p) => {
                const inner = <>{p.logo_url && <img src={p.logo_url} alt="" width={22} height={22} loading="lazy" referrerPolicy="no-referrer" />} {p.name}</>;
                const key = `${group}-${p.id ?? p.name}`;
                return p.search_url
                  ? <a key={key} className="chip" href={p.search_url} target="_blank" rel="noreferrer noopener" title={t("Buscar el título en {name}", { name: p.name })}>{inner}</a>
                  : <span key={key} className="chip">{inner}</span>;
              })}
            </div>
          </div>
        ))}
        {watch?.link && <p className="small"><a href={watch.link} target="_blank" rel="noreferrer noopener">{t("Ver todas las opciones con sus enlaces")}</a></p>}
      </div>
    </div>
  );
}

/** What each tracker has of the Sonarr/Radarr library: what was uploaded, and what could still be. */
export default function Trackers() {
  useLang();
  const nav = useNavigate();
  const [trackers, setTrackers] = useState<{ name: string; uploads: number; games?: boolean }[] | null>(null);
  const [tracker, setTracker] = useState<string | null>(null);
  const [view, setView] = useState<"uploads" | "requests" | "radarr" | "sonarr" | "romm">("uploads");
  const [hasRomm, setHasRomm] = useState(false);
  const takesGames = (trackers ?? []).find((x) => x.name === tracker)?.games !== false;   // a tracker without games has no use for the games tab
  const [uploads, setUploads] = useState<Upload[] | null>(null);
  const [mine, setMine] = useState<Mine | null>(null);
  const [requests, setRequests] = useState<Requests | null>(null);
  const [rows, setRows] = useState<Row[] | null>(null);
  const [checks, setChecks] = useState<Record<string, Check>>({});
  const [onlyMissing, setOnlyMissing] = useState(true);
  const [q, setQ] = useState("");
  const [opened, setOpened] = useState<Set<number>>(new Set());   // the requests currently expanded
  const [country, setCountry] = useState(loadCountry);
  const [providers, setProviders] = useState<Platform[]>([]);            // the platforms of the country, to filter the requests by
  const [chosen, setChosen] = useState<number[]>([]);                    // none chosen = no filter
  const [avail, setAvail] = useState<Record<string, Platform[]> | null>(null);   // "kind:tmdb_id" -> platforms, asked once a platform is chosen
  const [availBusy, setAvailBusy] = useState(false);
  const [reqKind, setReqKind] = useState<"any" | "movie" | "tv">("any");
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api<{ name: string; uploads: number; games?: boolean }[]>("/tracker-library")
      .then((r) => { setTrackers(r); setTracker((cur) => cur ?? r[0]?.name ?? null); })
      .catch((e) => { setError((e as Error).message); setTrackers([]); });
  }, []);

  useEffect(() => { api<{ romm: boolean }>("/romm/status").then((r) => setHasRomm(r.romm)).catch(() => setHasRomm(false)); }, []);

  const offered = useMemo(() => providers.slice(0, 12), [providers]);

  useEffect(() => {
    saveCountry(country);
    setChosen([]);
    setAvail(null);
    api<Platform[]>(`/tmdb/providers?${new URLSearchParams({ country })}`).then(setProviders).catch(() => setProviders([]));
  }, [country]);
  useEffect(() => { setAvail(null); }, [requests]);                       // another tracker, or a reload: the titles may be others
  useEffect(() => {
    if (view !== "requests" || chosen.length === 0 || avail !== null || !requests) return;
    const titles = [...new Map(requests.items.filter((i) => i.tmdb_id).map((i) => [`${i.kind}:${i.tmdb_id}`, { id: i.tmdb_id, kind: i.kind }])).values()].slice(0, 200);
    setAvailBusy(true);
    api<Record<string, Platform[]>>("/tmdb/availability", { method: "POST", json: { country, titles } })
      .then(setAvail).catch(() => setAvail({})).finally(() => setAvailBusy(false));
  }, [view, chosen, avail, requests, country]);

  const load = useCallback(async () => {
    if (!tracker) return;
    setError(null);
    setChecks({});
    const path = `/tracker-library/${encodeURIComponent(tracker)}`;
    setMine(null);
    api<Mine>(`${path}/mine`).then(setMine).catch((e) => setMine({ configured: true, items: [], error: (e as Error).message }));
    setRequests(null);
    api<Requests>(`${path}/requests`).then(setRequests).catch((e) => setRequests({ items: [], error: (e as Error).message }));
    try {
      if (view === "uploads" || view === "requests") { setUploads(null); setUploads(await api<Upload[]>(`${path}/uploads`)); }
      else { setRows(null); setRows(await api<Row[]>(`${path}/library?source=${view}`)); }
    } catch (e) { setError((e as Error).message); if (view === "uploads") setUploads([]); else if (view !== "requests") setRows([]); }
  }, [tracker, view]);
  useEffect(() => { void load(); }, [load]);
  useEffect(() => { if (view === "romm" && !takesGames) setView("uploads"); }, [view, takesGames]);   // another tracker was chosen while the games tab was open

  async function check(row: Row): Promise<void> {
    try {
      const out = await api<Lookup[]>("/duplicates/lookup", { method: "POST", json: { tmdb_id: row.tmdb_id, igdb_id: row.igdb_id, kind: row.kind, season: row.season, trackers: [tracker] } });
      const r = out[0];
      setChecks((c) => ({ ...c, [row.key]: r.error ? { error: r.error } : { total: r.total, first: r.items[0] ?? null } }));
    } catch (e) { setChecks((c) => ({ ...c, [row.key]: { error: (e as Error).message } })); }
  }
  async function checkMany(todo: Row[]) {
    setBusy("check");
    for (const row of todo.slice(0, CHECK_AT_ONCE)) { await check(row); await wait(400); }
    setBusy(null);
  }
  async function upload(row: Row) {
    if (!row.path || !tracker) return;
    setBusy(row.key);
    setError(null);
    try {
      const job = await api<Job>("/jobs", { method: "POST", json: { source: row.path, trackers: [tracker], in_library: true } });
      nav(`/jobs/${job.id}`);
    } catch (e) { setError((e as Error).message); setBusy(null); }
  }

  const mineKeys = useMemo(() => new Set((mine?.items ?? []).filter((i) => i.tmdb_id).map((i) => `${i.kind}:${i.tmdb_id}:${i.kind === "tv" ? i.season ?? "" : ""}`)), [mine]);
  const done = useCallback((r: Row) => !!r.uploaded || (r.kind !== "game" && mineKeys.has(`${r.kind}:${r.tmdb_id}:${r.kind === "tv" ? r.season ?? "" : ""}`)), [mineKeys]);
  const asked = useMemo(() => {
    const m = new Map<string, Req>();
    for (const i of requests?.items ?? []) if (i.tmdb_id) m.set(`${i.kind}:${i.tmdb_id}:${i.kind === "tv" ? i.season ?? "" : ""}`, i);
    return m;
  }, [requests]);
  const requested = (r: Row) => asked.get(`${r.kind}:${r.tmdb_id}:${r.kind === "tv" ? r.season ?? "" : ""}`);
  const shownRequests = useMemo(() => {
    const term = q.trim().toLowerCase();
    return (requests?.items ?? []).filter((i) => (!term || i.name.toLowerCase().includes(term)) && (reqKind === "any" || i.kind === reqKind) && (chosen.length === 0 || !avail || (avail[`${i.kind}:${i.tmdb_id}`] ?? []).some((p) => chosen.includes(p.id))));
  }, [requests, q, reqKind, chosen, avail]);
  const shown = useMemo(() => {
    const term = q.trim().toLowerCase();
    return (rows ?? []).filter((r) => (!term || r.title.toLowerCase().includes(term)) && (!onlyMissing || (!done(r) && !onTracker(checks[r.key]))));
  }, [rows, q, onlyMissing, checks, done]);
  const unchecked = shown.filter((r) => !done(r) && !checks[r.key] && (r.kind !== "game" || !!r.igdb_id));

  const status = (r: Row) => {
    if (r.uploaded) return <span className="chip on">{t("Subido")}</span>;
    if (done(r)) return <span className="chip on">{t("Subido (por tu cuenta)")}</span>;
    const c = checks[r.key];
    if (!c) return <span className="muted small">{t("Sin comprobar")}</span>;
    if ("error" in c) return <span className="error small">{c.error}</span>;
    if (c.total === 0) return <span className="chip">{t("Falta")}</span>;
    const label = t("En el tracker ({n})", { n: c.total });
    return <span className="chip on">{c.first?.link ? <a href={c.first.link} target="_blank" rel="noreferrer">{label}</a> : label}</span>;
  };

  return (
    <>
      <h2>{t("Trackers")}</h2>
      {trackers && trackers.length === 0 && <p className="muted">{t("Aún no hay trackers configurados.")}</p>}
      <div className="chips" role="tablist" aria-label={t("Trackers")}>
        {(trackers ?? []).map((x) => (
          <button key={x.name} type="button" role="tab" aria-selected={tracker === x.name} className={tracker === x.name ? "" : "ghost"} onClick={() => setTracker(x.name)}>
            <TrackerIcon name={x.name} /> {x.name} · {x.uploads}
          </button>
        ))}
      </div>
      {tracker && (
        <>
          <div className="row acc-row-y">
            <button type="button" className={view === "uploads" ? "" : "ghost"} onClick={() => setView("uploads")}>{t("Subido")}</button>
            <button type="button" className={view === "requests" ? "" : "ghost"} onClick={() => setView("requests")}>{t("Peticiones")}{requests && requests.items.length > 0 ? ` · ${requests.items.length}` : ""}</button>
            <button type="button" className={view === "radarr" ? "" : "ghost"} onClick={() => setView("radarr")}>{t("Películas (Radarr)")}</button>
            <button type="button" className={view === "sonarr" ? "" : "ghost"} onClick={() => setView("sonarr")}>{t("Series (Sonarr)")}</button>
            {hasRomm && takesGames && <button type="button" className={view === "romm" ? "" : "ghost"} onClick={() => setView("romm")}>{t("Juegos (RomM)")}</button>}
          </div>
          <ErrorNote error={error} />

          {view === "uploads" && (
            <>
              {mine && !mine.configured && <p className="hint">{t("Escribe tu usuario en este tracker (Ajustes → Trackers) para ver también lo que subiste por tu cuenta.")}</p>}
              {mine?.error && <p className="error small">{mine.error}</p>}
              {mine && mine.items.length > 0 && (
                <>
                  <h3>{t("En el tracker ({n})", { n: mine.items.length })}</h3>
                  <div className="card table-wrap"><table>
                    <thead><tr><th>{t("Release")}</th><th>{t("Fecha")}</th><th>{t("Origen")}</th></tr></thead>
                    <tbody>
                      {mine.items.map((i, n) => {
                        const app = madeHere(i, uploads ?? []);
                        return (
                          <tr key={`${i.link}-${n}`}>
                            <td>{i.link ? <a href={i.link} target="_blank" rel="noreferrer">{i.name}</a> : i.name}</td>
                            <td className="small muted">{i.at ? fmtDate(i.at) : ""}</td>
                            <td className="small">{app ? <Link to={`/jobs/${app.job_id}`}>AutoUploadrr</Link> : <span className="muted">{t("A mano")}</span>}</td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table></div>
                  <h3>{t("Subido con AutoUploadrr")}</h3>
                </>
              )}
              {uploads === null && <Skeleton lines={4} table />}
              {uploads && uploads.length === 0 && <p className="muted">{t("AutoUploadrr aún no ha subido nada a este tracker.")}</p>}
              {uploads && uploads.length > 0 && (
                <div className="card table-wrap"><table>
                  <thead><tr><th>{t("Release")}</th><th>{t("Fecha")}</th><th /></tr></thead>
                  <tbody>
                    {uploads.map((u) => (
                      <tr key={u.job_id}>
                        <td><Link to={`/jobs/${u.job_id}`}>{u.name}</Link></td>
                        <td className="small muted">{u.at ? fmtDate(u.at) : ""}</td>
                        <td>{u.url && <a href={u.url} target="_blank" rel="noreferrer">{t("Ver en el tracker")}</a>}</td>
                      </tr>
                    ))}
                  </tbody>
                </table></div>
              )}
            </>
          )}

          {view === "requests" && (
            <>
              <div className="row">
                <input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder={t("Filtrar por título")} aria-label={t("Filtrar por título")} className="acc-grow-200" />
                <select value={reqKind} onChange={(e) => setReqKind(e.target.value as typeof reqKind)} aria-label={t("Tipo")}>
                  <option value="any">{t("Películas y series")}</option>
                  <option value="movie">{t("Películas")}</option>
                  <option value="tv">{t("Series")}</option>
                </select>
                <select value={country} onChange={(e) => setCountry(e.target.value)} aria-label={t("País")}>
                  {COUNTRIES.map((c) => <option key={c} value={c}>{countryName(c, getLang())}</option>)}
                </select>
              </div>
              {offered.length > 0 && (
                <div className="chips" role="group" aria-label={t("Plataformas más habituales")}>
                  {offered.map((p) => (
                    <button type="button" key={p.id} className={chosen.includes(p.id) ? "chip on" : "chip"} aria-pressed={chosen.includes(p.id)} onClick={() => setChosen(choosePlatform(chosen, p.id))}>{p.name}</button>
                  ))}
                </div>
              )}
              {chosen.length > 0 && availBusy && <p className="muted small">{t("Buscando…")}</p>}
              {requests?.error && <p className="error small">{requests.error}</p>}
              {requests === null && <Skeleton lines={4} table />}
              {requests && !requests.error && shownRequests.length === 0 && <p className="muted">{t("No hay peticiones abiertas en este tracker.")}</p>}
              {shownRequests.length > 0 && (
                <div>
                  {shownRequests.map((i) => (
                    <details key={i.id} className="card acc-req" onToggle={(e) => { const open = (e.currentTarget as HTMLDetailsElement).open; setOpened((s) => open === s.has(i.id) ? s : new Set(open ? [...s, i.id] : [...s].filter((x) => x !== i.id))); }}>
                      <summary>
                        <span className="acc-req-name">{i.name}</span>
                        <span className="chip">{i.kind === "tv" ? (i.season !== null ? t("Serie · T{n}", { n: i.season }) : t("Serie")) : t("Película")}</span>
                        {avail && (avail[`${i.kind}:${i.tmdb_id}`] ?? []).slice(0, 4).map((p) => <span key={p.id} className="chip">{p.name}</span>)}
                        {i.claimed ? <span className="chip on">{t("Reclamada")}</span> : <span className="chip">{t("Abierta")}</span>}
                      </summary>
                      <div className="acc-req-body">
                        <p className="small muted">{t("Recompensa")}: {i.bounty}{i.at ? ` · ${fmtDate(i.at)}` : ""}</p>
                        <div>
                          <strong className="small">{t("Comentario")}</strong>
                          <p className="acc-req-comment small">{plainComment(i.comment) || "—"}</p>
                        </div>
                        {opened.has(i.id) && i.tmdb_id && <RequestPlatforms tmdbId={i.tmdb_id} kind={i.kind} title={i.name.replace(/\s+S\d{1,2}(E\d{1,3})?$/i, "")} />}
                        <div className="row">
                          <Link className="chip" to={`/search?${new URLSearchParams({ q: i.name.replace(/\s+S\d{1,2}(E\d{1,3})?$/i, ""), kind: i.kind })}`}>{t("Buscar")}</Link>
                          {i.link && <a className="chip" href={i.link} target="_blank" rel="noreferrer">{t("Ver en el tracker")}</a>}
                        </div>
                      </div>
                    </details>
                  ))}
                </div>
              )}
            </>
          )}

          {(view === "radarr" || view === "sonarr" || view === "romm") && (
            <>
              <div className="row">
                <input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder={t("Filtrar por título")} aria-label={t("Filtrar por título")} className="acc-grow-200" />
                <label className="small"><input type="checkbox" checked={onlyMissing} onChange={(e) => setOnlyMissing(e.target.checked)} /> {t("Solo lo que falta")}</label>
                <button type="button" className="ghost" disabled={busy !== null || unchecked.length === 0} onClick={() => void checkMany(unchecked)}>
                  {busy === "check" ? t("Comprobando…") : t("Comprobar en el tracker ({n})", { n: Math.min(unchecked.length, CHECK_AT_ONCE) })}
                </button>
              </div>
              <p className="hint">{t("«Subido» es lo que subió AutoUploadrr o tu usuario (si lo has puesto en Ajustes). «En el tracker» sale de preguntarle al tracker por el título, así que incluye también lo de otros.")}</p>
              {rows === null && <Skeleton lines={5} table />}
              {rows && shown.length === 0 && <p className="muted">{t("No hay nada que mostrar.")}</p>}
              {shown.length > 0 && (
                <div className="card table-wrap"><table>
                  <thead><tr><th>{t("Título")}</th><th>{t("Episodios")}</th><th>{t("Estado")}</th><th /></tr></thead>
                  <tbody>
                    {shown.map((r) => (
                      <tr key={r.key}>
                        <td>{r.title}{r.year ? ` (${r.year})` : ""}{r.platform && !r.pack && <span className="muted"> · {r.platform}</span>}{r.pack && <span className="muted"> · {t("sistema completo")}</span>}{r.season !== null && <span className="muted"> · {t("Temporada {n}", { n: r.season })}</span>}</td>
                        <td className="small muted">{r.pack && r.episodes ? t("{n} ROMs", { n: r.episodes.have }) : r.episodes ? `${r.episodes.have}/${r.episodes.total}` : ""}</td>
                        <td>{status(r)}{requested(r)?.link && <> <a className="chip" href={requested(r)!.link!} target="_blank" rel="noreferrer">{t("Pedida")}</a></>}</td>
                        <td><div className="row acc-row-end">
                          {!done(r) && !checks[r.key] && (r.kind !== "game" || !!r.igdb_id) && <button type="button" className="ghost" disabled={busy !== null} onClick={() => { setBusy("check"); void check(r).finally(() => setBusy(null)); }}>{t("Comprobar")}</button>}
                          {r.uploaded
                            ? <Link to={`/jobs/${r.uploaded.job_id}`}>{t("Ver trabajo")}</Link>
                            : done(r) ? null : <button type="button" disabled={busy !== null || !r.path} title={r.path ? undefined : t("Los episodios están en carpetas distintas: sube esta temporada desde «Nuevo job»")} onClick={() => void upload(r)}>{busy === r.key ? t("Creando…") : t("Subir")}</button>}
                        </div></td>
                      </tr>
                    ))}
                  </tbody>
                </table></div>
              )}
            </>
          )}
        </>
      )}
    </>
  );
}

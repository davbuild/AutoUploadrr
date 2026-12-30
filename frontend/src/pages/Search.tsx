import { useEffect, useState, type FormEvent } from "react";
import { useSearchParams } from "react-router-dom";
import { api } from "../api";
import { ErrorNote, Skeleton } from "../components";
import { getLang, t, useLang } from "../i18n";
import { COUNTRIES, GROUP_LABELS, choosePlatform as choose, countryName, loadCountry, loadOnlyAvailable, platformParams, saveCountry, saveOnlyAvailable, shownGroups, type Watch } from "../watch";
import NewsFeed from "./News";
import "../styles/jobs.css";
import "../styles/news.css";

export interface Platform { id: number; name: string; logo_url: string | null; short?: string }
export interface Hit { id: number; kind: "movie" | "tv"; title: string; year: number | null; overview: string; poster_url: string | null; platforms?: string[] | null; platform_icons?: Platform[] }
type Loaded<T> = T | { loading: true } | { error: string };

const isLoading = (x: unknown): x is { loading: true } => typeof x === "object" && x !== null && "loading" in x;
const isError = (x: unknown): x is { error: string } => typeof x === "object" && x !== null && "error" in x;

/** Search a movie or series, see on which platforms it is available in a country, and, while nothing is searched, what the platforms added lately. */
export default function Search() {
  useLang();
  const [query, setQuery] = useState("");
  const [kind, setKind] = useState<"any" | "movie" | "tv">("any");
  const [country, setCountry] = useState(loadCountry);
  const [only, setOnly] = useState(loadOnlyAvailable);                       // only titles that a platform carries in the country
  const [hits, setHits] = useState<Hit[] | null>(null);
  const [last, setLast] = useState<{ q: string; kind: string } | null>(null);   // what the shown results are for, to repeat it when the filter changes
  const [platforms, setPlatforms] = useState<Platform[]>([]);                 // the streaming platforms of the country
  const [platformsReady, setPlatformsReady] = useState(false);
  const [providerIds, setProviderIds] = useState<number[]>([]);               // the platforms chosen to filter by; none chosen = all of them, no filter
  const picked = providerIds.join(",");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => { saveCountry(country); }, [country]);
  useEffect(() => { saveOnlyAvailable(only); }, [only]);
  useEffect(() => {
    let live = true;
    setProviderIds([]);                                                        // platforms differ per country
    setPlatformsReady(false);
    api<Platform[]>(`/justwatch/packages?${new URLSearchParams({ country })}`).then((p) => { if (live) { setPlatforms(p); setPlatformsReady(true); } })
      .catch(() => { if (live) { setPlatforms([]); setPlatformsReady(true); } });
    return () => { live = false; };
  }, [country]);

  const effective = providerIds.filter((id) => platforms.some((p) => p.id === id));
  const shorts = platforms.filter((p) => effective.includes(p.id)).map((p) => p.short ?? "").filter(Boolean);    // none picked: the server's main ones

  async function run(q: string, k: string) {
    setBusy(true);
    setError(null);
    try {
      setHits(await api<Hit[]>(`/tmdb/search?${new URLSearchParams({ q, kind: k, ...platformParams(country, only, effective) })}`));
      setLast({ q, kind: k });
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  // the filter or the country changed: the shown results are for the old ones, so ask again for the same search
  useEffect(() => { if (last) void run(last.q, kind); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [country, only, picked, kind]);

  // arriving from a link (a tracker request) with the title and type already chosen: search right away
  const [params] = useSearchParams();
  useEffect(() => {
    const q = (params.get("q") ?? "").trim();
    if (q.length < 2) return;
    const k = params.get("kind") === "movie" || params.get("kind") === "tv" ? (params.get("kind") as "movie" | "tv") : "any";
    setQuery(q);
    setKind(k);
    void run(q, k);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [params]);

  function search(e: FormEvent) {
    e.preventDefault();
    const q = query.trim();
    if (q.length < 2) { setError(t("Escribe al menos 2 letras para buscar.")); return; }
    void run(q, kind);
  }

  function clear() {
    setHits(null);
    setLast(null);
    setQuery("");
    setError(null);
  }

  const toggle = (id: number) => setProviderIds(choose(effective, id));
  const lang = getLang();
  return (
    <>
      <h2>{t("Buscar")}</h2>
      <form className="card form" onSubmit={search}>
        <p className="hint job-flush">{t("Busca una película o serie y mira en qué plataformas está disponible en un país. Sin buscar, ves lo último que han añadido las plataformas.")}</p>
        <div className="row">
          <input type="search" value={query} onChange={(e) => setQuery(e.target.value)} placeholder={t("Título")} aria-label={t("Título")} className="job-grow" />
          <button disabled={busy}>{busy ? t("Buscando…") : t("Buscar")}</button>
          {hits && <button type="button" className="ghost" onClick={clear}>{t("Ver las novedades")}</button>}
        </div>
        <label className="inline">
          <input type="checkbox" checked={only} onChange={(e) => setOnly(e.target.checked)} /> {t("Solo las que ya están en plataformas")} <span className="muted small">({countryName(country, lang)})</span>
        </label>
        <ErrorNote error={error} />
      </form>

      {platforms.length > 0 && (
        <div className="news-platforms" role="group" aria-label={t("Plataformas")}>
          {platforms.map((p) => (
            <button key={p.id} type="button" aria-pressed={effective.length === 0 || effective.includes(p.id)} aria-label={p.name} onClick={() => toggle(p.id)}
                    title={p.name}>
              {p.logo_url ? <img src={p.logo_url} alt="" loading="lazy" referrerPolicy="no-referrer" /> : <span>{p.name}</span>}
            </button>
          ))}
        </div>
      )}
      <div className="news-filters">
        <div className="news-tabs" role="group" aria-label={t("Tipo")}>
          {([["any", "Ver todo"], ["movie", "Películas"], ["tv", "Series"]] as ["any" | "movie" | "tv", string][]).map(([k, label]) => (
            <button key={k} type="button" aria-pressed={kind === k} onClick={() => setKind(k)}>{t(label)}</button>
          ))}
        </div>
        <select value={country} onChange={(e) => setCountry(e.target.value)} aria-label={t("País")}>
          {COUNTRIES.map((c) => <option key={c} value={c}>{countryName(c, lang)}</option>)}
        </select>
        {effective.length > 0 && <button type="button" className="ghost" onClick={() => setProviderIds([])}>{t("Quitar el filtro de plataformas")}</button>}
      </div>

      {busy && <Skeleton lines={4} table />}
      {hits && hits.length === 0 && <p className="muted">{effective.length ? t("Ningún resultado está en {platform} en {country}.", { platform: names(effective, platforms), country: countryName(country, lang) }) : only ? t("Ningún resultado está en plataformas en {country}. Quita el filtro para ver todos.", { country: countryName(country, lang) }) : t("Sin resultados. Prueba con otro título o con el nombre original.")}</p>}
      {hits && hits.length > 0 && <TitleList key={`${country}:${only}:${picked}`} heading={t("Resultados de TMDb")} hits={hits} country={country} only={only} />}

      {!hits && <NewsFeed country={country} kind={kind} shorts={shorts} ready={platformsReady} />}
    </>
  );
}

const names = (ids: number[], all: Platform[]) => ids.map((id) => all.find((p) => p.id === id)?.name).filter(Boolean).join(", ");

function TitleList({ heading, hits, country, only, nested = false }: { heading: string; hits: Hit[]; country: string; only: boolean; nested?: boolean }) {
  return (
    <section aria-label={heading}>
      <h3 className={nested ? "job-heading small muted" : "job-heading"}>{heading}</h3>
      <ul className="watchlist">
        {hits.map((h) => <TitleCard key={`${h.kind}:${h.id}`} hit={h} country={country} only={only} nested={nested} />)}
      </ul>
    </section>
  );
}

/** One title: where to watch it in the chosen country and, on the top level, what to look at next. */
function TitleCard({ hit, country, only, nested }: { hit: Hit; country: string; only: boolean; nested: boolean }) {
  useLang();
  const [panel, setPanel] = useState<"watch" | "reco" | null>(null);
  const [watch, setWatch] = useState<Record<string, Loaded<Watch>>>({});          // by country
  const [reco, setReco] = useState<Loaded<Hit[]> | null>(null);
  const lang = getLang();

  async function showWatch() {
    setPanel(panel === "watch" ? null : "watch");
    const known = watch[country];
    if (known && !isError(known)) return;                                         // loaded or loading; an error is tried again
    setWatch((w) => ({ ...w, [country]: { loading: true } }));
    try {
      const params = new URLSearchParams({ id: String(hit.id), kind: hit.kind, country, title: hit.title });
      const result = await api<Watch>(`/tmdb/watch?${params}`);
      setWatch((w) => ({ ...w, [country]: result }));
    } catch (err) {
      setWatch((w) => ({ ...w, [country]: { error: (err as Error).message } }));
    }
  }

  async function showReco() {
    setPanel(panel === "reco" ? null : "reco");
    if (reco && !isError(reco)) return;
    setReco({ loading: true });
    try {
      setReco(await api<Hit[]>(`/tmdb/recommendations?${new URLSearchParams({ id: String(hit.id), kind: hit.kind, ...platformParams(country, only) })}`));
    } catch (err) {
      setReco({ error: (err as Error).message });
    }
  }

  const entry = watch[country];
  return (
    <li className="card">
      <div className="watchhead clickable" onClick={(e) => { if (!(e.target as HTMLElement).closest("button, a")) void showWatch(); }}>
        {hit.poster_url ? <img className="thumb" src={hit.poster_url} alt="" loading="lazy" referrerPolicy="no-referrer" /> : <span className="thumb" aria-hidden="true" />}
        <div className="job-fill">
          <button type="button" className="titlelink" aria-expanded={panel === "watch"} title={t("¿Dónde verla?")} onClick={() => void showWatch()}>
            <strong>{hit.title}</strong> <span className="muted" aria-hidden="true">{panel === "watch" ? "▾" : "▸"}</span>
          </button> <span className="muted">{hit.year ?? ""} · {hit.kind === "tv" ? t("Serie") : t("Película")}</span>
          {hit.overview && <p className="small muted job-mt4">{hit.overview}</p>}
          {hit.platforms && hit.platforms.length > 0 && (
            <p className="small job-platforms">
              <span className="muted">{t("En:")}</span>
              {hit.platform_icons?.length
                ? hit.platform_icons.map((p) => p.logo_url
                    ? <span key={p.id} title={p.name}><img src={p.logo_url} alt={p.name} width={24} height={24} className="job-logo" loading="lazy" referrerPolicy="no-referrer" /></span>
                    : <span key={p.id} className="chip">{p.name}</span>)
                : hit.platforms.join(", ")}
            </p>
          )}
          {hit.platforms && hit.platforms.length === 0 && <p className="small muted job-mt4">{t("Sin plataformas en {country}", { country: countryName(country, lang) })}</p>}
        </div>
        <div className="watchbtns">
          {!nested && <button type="button" className="ghost" aria-expanded={panel === "reco"} onClick={() => void showReco()}>{t("Recomendaciones")}</button>}
        </div>
      </div>

      {panel === "watch" && (
        <div className="watchbody" aria-live="polite">
          {(!entry || isLoading(entry)) && <p className="muted small">{t("Consultando…")}</p>}
          {isError(entry) && <p className="error small">{entry.error}</p>}
          {entry && "groups" in entry && (
            <>
              {!entry.available && <p className="muted small">{t("No hay datos de plataformas para {country}.", { country: countryName(country, lang) })}</p>}
              {shownGroups(entry).map(([group, providers]) => (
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
              {entry.link && <p className="small job-mt8"><a href={entry.link} target="_blank" rel="noreferrer noopener">{t("Ver todas las opciones con sus enlaces")}</a></p>}
              <p className="hint job-mt6">{t("Datos de plataformas de JustWatch, a través de TMDb. Los enlaces de cada plataforma son búsquedas del título; el enlace de arriba lista las opciones.")}</p>
            </>
          )}
        </div>
      )}

      {panel === "reco" && (
        <div className="watchbody" aria-live="polite">
          {(!reco || isLoading(reco)) && <p className="muted small">{t("Consultando…")}</p>}
          {isError(reco) && <p className="error small">{reco.error}</p>}
          {Array.isArray(reco) && reco.length === 0 && <p className="muted small">{t("TMDb no tiene recomendaciones para este título.")}</p>}
          {Array.isArray(reco) && reco.length > 0 && <TitleList heading={t("Si te gustó «{title}», prueba con:", { title: hit.title })} hits={reco} country={country} only={only} nested />}
        </div>
      )}
    </li>
  );
}

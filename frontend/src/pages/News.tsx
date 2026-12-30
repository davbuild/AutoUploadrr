import { useEffect, useState } from "react";
import { api } from "../api";
import { ErrorNote, Skeleton } from "../components";
import { getLang, t, useLang } from "../i18n";
import { type Hit } from "./Search";
import "../styles/jobs.css";
import "../styles/news.css";

type Have = "uploaded" | "library" | "job";
interface NewHit extends Hit { season: string; offer: string | null; justwatch_url: string | null; have: Have | null }
interface Day { date: string; groups: { platform: { id: number; name: string; logo_url: string | null }; titles: NewHit[] }[] }

const OFFER_BADGE: Record<string, string> = { free: "Gratis", ads: "Gratis", rent: "Alquiler", buy: "Compra" };       // a subscription is the usual case: no badge
const HAVE_LABEL: Record<Have, string> = { uploaded: "Subido", library: "En biblioteca", job: "Con trabajo" };
const MONETIZATION: [string, string][] = [["", "Todas las ofertas"], ["flatrate", "Con suscripción"], ["free", "Gratis"], ["ads", "Gratis con anuncios"], ["rent", "Alquiler"], ["buy", "Compra"]];

/** What the streaming platforms added in the last days, day by day, as justwatch.com/es/peliculas/nuevo (the data comes from JustWatch).
 *  The search page decides the country, the kind of title and the platforms; the offer and the period are chosen here. */
export default function NewsFeed({ country, kind, shorts, ready }: { country: string; kind: "any" | "movie" | "tv"; shorts: string[]; ready: boolean }) {
  useLang();
  const [monetization, setMonetization] = useState("");
  const [days, setDays] = useState(3);
  const [hideHave, setHideHave] = useState(() => localStorage.getItem("news-hide-have") === "1");
  const [feed, setFeed] = useState<Day[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const key = shorts.join(",");

  useEffect(() => {
    if (!ready) return;                                                      // wait for what decides the platforms
    let live = true;
    setFeed(null);
    setError(null);
    setOpen(null);
    const params = new URLSearchParams({ country, kind, days: String(days), ...(key ? { platform: key } : {}), ...(monetization ? { monetization } : {}) });
    api<Day[]>(`/justwatch/new?${params}`).then((d) => live && setFeed(d)).catch((e: Error) => { if (live) { setError(e.message); setFeed([]); } });
    return () => { live = false; };
  }, [country, kind, days, key, monetization, ready]);

  const shown = (feed ?? []).map((day) => ({ ...day, groups: day.groups.map((g) => ({ ...g, titles: hideHave ? g.titles.filter((h) => !h.have) : g.titles })).filter((g) => g.titles.length > 0) }))
    .filter((day) => day.groups.length > 0);
  const lang = getLang();
  const today = new Date().toISOString().slice(0, 10);
  const yesterday = new Date(Date.now() - 864e5).toISOString().slice(0, 10);
  const dayName = (date: string) => date === today ? t("Hoy") : date === yesterday ? t("Ayer")
    : new Date(`${date}T12:00:00`).toLocaleDateString(lang, { weekday: "long", day: "numeric", month: "long" });

  return (
    <section aria-label={t("Novedades")}>
      <div className="news-filters">
        <h3 className="news-title">{t("Novedades")}</h3>
        <select value={monetization} onChange={(e) => setMonetization(e.target.value)} aria-label={t("Oferta")}>
          {MONETIZATION.map(([v, label]) => <option key={v} value={v}>{t(label)}</option>)}
        </select>
        <select value={days} onChange={(e) => setDays(Number(e.target.value))} aria-label={t("Periodo")}>
          <option value={1}>{t("Hoy")}</option>
          <option value={3}>{t("Últimos 3 días")}</option>
          <option value={7}>{t("Última semana")}</option>
        </select>
        <label className="check">
          <input type="checkbox" checked={hideHave} onChange={(e) => { setHideHave(e.target.checked); localStorage.setItem("news-hide-have", e.target.checked ? "1" : "0"); }} />
          {t("Ocultar lo que ya tengo")}
        </label>
      </div>

      <ErrorNote error={error} />
      {feed === null && <Skeleton lines={5} table />}
      {feed && shown.length === 0 && !error && <p className="muted">{feed.length > 0 ? t("Ya tienes todo lo que hay de nuevo con estos filtros.") : t("No hay novedades con estos filtros.")}</p>}
      {shown.map((day) => (
        <section key={day.date} className="news-day" aria-label={dayName(day.date)}>
          <h3><span>{dayName(day.date)}</span></h3>
          {day.groups.map((group) => {
            const groupKey = `${day.date}:${group.platform.id}`;
            const selected = open?.startsWith(`${groupKey}:`) ? group.titles.find((h) => `${groupKey}:${h.kind}:${h.id}` === open) : undefined;
            return (
              <div key={groupKey} className="news-group">
                <header title={group.platform.name}>
                  {group.platform.logo_url ? <img src={group.platform.logo_url} alt={group.platform.name} referrerPolicy="no-referrer" /> : <strong>{group.platform.name}</strong>}
                  <span>{group.titles.length === 1 ? t("1 título") : t("{n} títulos", { n: group.titles.length })}</span>
                </header>
                <div className="news-grid">
                  {group.titles.map((h) => {
                    const id = `${groupKey}:${h.kind}:${h.id}`;
                    return (
                      <button key={id} type="button" className={`news-poster${h.have ? " have" : ""}`} aria-expanded={open === id} title={`${h.title}${h.year ? ` (${h.year})` : ""}`}
                              onClick={() => setOpen(open === id ? null : id)}>
                        {h.poster_url ? <img src={h.poster_url} alt={h.title} loading="lazy" referrerPolicy="no-referrer" /> : <span className="noimg">{h.title}</span>}
                        {h.offer && OFFER_BADGE[h.offer] && <span className="badge offer">{t(OFFER_BADGE[h.offer])}</span>}
                        {h.season && <span className="badge season">{h.season}</span>}
                        {h.have && <span className={`have-mark ${h.have}`} title={t(HAVE_LABEL[h.have])}>✓ {t(HAVE_LABEL[h.have])}</span>}
                      </button>
                    );
                  })}
                </div>
                {selected && (
                  <div className="news-detail">
                    <div className="row">
                      <strong>{selected.title}</strong>
                      <span className="muted">{selected.year ?? ""} · {selected.kind === "tv" ? t("Serie") : t("Película")}{selected.season ? ` · ${selected.season}` : ""}</span>
                      <span className="job-fill" />
                      {selected.justwatch_url && <a href={selected.justwatch_url} target="_blank" rel="noreferrer noopener">{t("Ver en JustWatch")}</a>}
                    </div>
                  </div>
                )}
              </div>
            );
          })}
        </section>
      ))}
      <p className="hint">{t("Datos de JustWatch.")}</p>
    </section>
  );
}

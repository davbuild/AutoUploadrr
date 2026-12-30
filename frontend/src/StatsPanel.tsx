import { useEffect, useState } from "react";
import { api } from "./api";
import { barGeometry, fmtDuration, percent, shortDay, type Day } from "./charts";
import { ErrorNote, Skeleton } from "./components";
import { t } from "./i18n";
import "./styles/panels.css";

interface Overview {
  days: number;
  per_day: Day[];
  per_tracker: { tracker: string; ok: number; failed: number }[];
  top_errors: { message: string; count: number }[];
  totals: { done: number; failed: number; cancelled: number; uploads_ok: number; uploads_failed: number; avg_done_seconds: number | null };
}

const W = 600;
const H = 120;

/** Charts and figures about finished work. Loaded when the panel is opened, not with the dashboard. */
export default function StatsPanel() {
  const [days, setDays] = useState(30);
  const [data, setData] = useState<Overview | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setData(null);
    api<Overview>(`/stats/overview?days=${days}`).then((d) => { setData(d); setError(null); }).catch((e) => setError((e as Error).message));
  }, [days]);

  const { bars, max } = barGeometry(data?.per_day ?? [], W, H);
  const labelEvery = Math.max(1, Math.ceil((data?.per_day.length ?? 1) / 8));

  return (
    <div className="stats">
      <div className="row pnl-mb8">
        <span className="muted small">{t("Trabajos terminados en los últimos")}</span>
        <select value={days} onChange={(e) => setDays(Number(e.target.value))} aria-label={t("Periodo")} className="pnl-w-auto">
          <option value={7}>{t("7 días")}</option><option value={30}>{t("30 días")}</option><option value={90}>{t("90 días")}</option>
        </select>
      </div>
      <ErrorNote error={error} />
      {!data && !error && <Skeleton lines={4} />}
      {data && (
        <>
          <div className="statrow">
            <div><strong>{data.totals.done}</strong><span>{t("completados")}</span></div>
            <div><strong className={data.totals.failed ? "bad" : ""}>{data.totals.failed}</strong><span>{t("fallidos")}</span></div>
            <div><strong>{data.totals.uploads_ok}</strong><span>{t("subidas a trackers")}</span></div>
            <div><strong className={data.totals.uploads_failed ? "bad" : ""}>{data.totals.uploads_failed}</strong><span>{t("subidas rechazadas")}</span></div>
            <div><strong>{fmtDuration(data.totals.avg_done_seconds)}</strong><span>{t("tiempo medio")}</span></div>
          </div>

          <svg className="chart" viewBox={`0 0 ${W} ${H + 22}`} role="img"
               aria-label={t("Trabajos terminados por día: {done} completados y {failed} fallidos", { done: data.totals.done, failed: data.totals.failed })}>
            <line x1="0" y1={H} x2={W} y2={H} className="axis" />
            <line x1="0" y1="0" x2={W} y2="0" className="axis dim" />
            <text x="0" y="-2" className="tick">{max}</text>
            {bars.map((b, i) => (
              <g key={b.day.date}>
                <title>{`${shortDay(b.day.date)}: ${b.day.done} completados, ${b.day.failed} fallidos`}</title>
                <rect x={b.x} y={b.failedY} width={b.width} height={b.failedH} className="bar-failed" />
                <rect x={b.x} y={b.doneY} width={b.width} height={b.doneH} className="bar-done" />
                {(bars.length - 1 - i) % labelEvery === 0 && <text x={b.x + b.width / 2} y={H + 15} textAnchor="middle" className="tick">{shortDay(b.day.date)}</text>}
              </g>
            ))}
          </svg>
          <p className="legend small muted"><span className="swatch done" /> {t("completados")} <span className="swatch failed" /> {t("fallidos")}</p>

          <div className="grid2">
            <div>
              <h4>{t("Por tracker")}</h4>
              {data.per_tracker.length === 0 ? <p className="muted small">{t("Todavía no hay subidas reales en este periodo.")}</p> : (
                <ul className="trackbars">
                  {data.per_tracker.map((entry) => (
                    <li key={entry.tracker}>
                      <span className="name">{entry.tracker}</span>
                      <span className="stack" role="img" aria-label={t("{ok} correctas y {failed} rechazadas", { ok: entry.ok, failed: entry.failed })}>
                        <span className="ok" style={{ width: percent(entry.ok, entry.ok + entry.failed) }} />
                        <span className="bad" style={{ width: percent(entry.failed, entry.ok + entry.failed) }} />
                      </span>
                      <span className="small muted">{entry.ok} / {entry.failed}</span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
            <div>
              <h4>{t("Errores más frecuentes")}</h4>
              {data.top_errors.length === 0 ? <p className="muted small">{t("Ninguno en este periodo.")}</p> : (
                <ol className="toperrors">
                  {data.top_errors.map((e) => <li key={e.message}><span className="count">{e.count}×</span> <span className="wrap small">{e.message}</span></li>)}
                </ol>
              )}
            </div>
          </div>
        </>
      )}
    </div>
  );
}

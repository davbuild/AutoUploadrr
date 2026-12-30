import { useState } from "react";
import { api, type Job } from "./api";
import { ErrorNote } from "./components";
import { t } from "./i18n";
import "./styles/panels.css";

interface Props {
  job: Job;
  onJob: (j: Job) => void;
}

/** Review-time screenshot manager: drop the ones you dislike or take a fresh set of frames. */
export default function ScreenshotsPanel({ job, onJob }: Props) {
  const shots = job.release?.screenshot_urls ?? [];
  const pack = Boolean(job.release?.meta.is_pack);          // a pack: pictures spread among its titles
  const game = job.release?.meta.kind === "game";            // a game has no video: its images are IGDB's
  const [count, setCount] = useState(Math.max(shots.length, 4));
  const [times, setTimes] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function run(fn: () => Promise<Job>) {
    setBusy(true);
    setError(null);
    try {
      onJob(await fn());
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const remove = (url: string) =>
    run(() => api<Job>(`/jobs/${job.id}/screenshots`, { method: "PUT", json: { urls: shots.filter((u) => u !== url) } }));
  const retake = () => run(() => api<Job>(`/jobs/${job.id}/screenshots`, { method: "POST", json: { count } }));
  const atTimes = () => run(() => api<Job>(`/jobs/${job.id}/screenshots`, { method: "POST", json: { times } }));

  return (
    <section className="shotpanel" aria-label={t("Capturas")}>
      <div className="row pnl-mb0">
        <h4 className="pnl-m0">{t("Capturas (")}{shots.length})</h4>
        <span className="spacer" />
        <label className="inline small">{t("Cantidad")}
          <input type="number" min={1} max={12} value={count} className="pnl-w64"
                 onChange={(e) => setCount(Math.min(12, Math.max(1, Number(e.target.value) || 1)))} />
        </label>
        <button type="button" className="ghost" disabled={busy || job.dry_run} onClick={retake}
                title={job.dry_run ? t("En dry-run no se suben imágenes al host") : undefined}>
          {busy ? t("Trabajando…") : game ? t("Otras imágenes de IGDB") : pack ? t("Otras capturas repartidas por el pack") : "Capturas nuevas"}
        </button>
      </div>
      {!game && !pack && <div className="row pnl-mb0">
        <label className="inline small pnl-flex1">{t("En estos instantes")}
          <input value={times} onChange={(e) => setTimes(e.target.value)} placeholder="1:23, 45:10, 1:02:03" aria-label={t("Instantes de las capturas")} className="pnl-minw180" />
        </label>
        <button type="button" className="ghost" disabled={busy || job.dry_run || !times.trim()} onClick={atTimes}>{t("Capturar ahí")}</button>
      </div>}
      {job.dry_run && <p className="hint">{t("Este trabajo es un dry-run: no se generan ni se suben capturas.")}</p>}
      <ErrorNote error={error} />
      {shots.length === 0 ? (
        <p className="muted small pnl-m0">{t("Sin capturas.")}</p>
      ) : (
        <div className="shotgrid">
          {shots.map((u) => (
            <figure key={u} className="shotcard">
              <a href={u} target="_blank" rel="noreferrer noopener">
                <img src={u} alt={t("Captura del release")} loading="lazy" referrerPolicy="no-referrer" />
              </a>
              <button type="button" className="ghost danger" disabled={busy} onClick={() => remove(u)} aria-label={t("Quitar esta captura")}>✕</button>
            </figure>
          ))}
        </div>
      )}
    </section>
  );
}

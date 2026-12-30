import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, fmtBytes, type JobStatus, type QueueState, type Stats } from "../api";
import { ErrorNote, Progress, Skeleton, STATUS_LABELS } from "../components";
import { diskLevel, diskUsedPercent } from "../health";
import { t } from "../i18n";
import "../styles/health.css";

interface HealthData {
  disk: Stats["disk"];
  jobs: Stats["jobs"];
  queue: QueueState;
  failed_jobs: { job_id: number; at: string; message: string }[];
  log_errors: { at: string; logger: string; message: string }[];
}

const REFRESH_MS = 15000;

/** A single look at how the service is doing: disk space, the queue and the latest errors. */
export default function Health() {
  const [data, setData] = useState<HealthData | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try { setData(await api<HealthData>("/system/health")); setError(null); } catch (e) { setError((e as Error).message); }
  }, []);
  useEffect(() => {
    load();
    const timer = setInterval(load, REFRESH_MS);
    return () => clearInterval(timer);
  }, [load]);

  const level = data ? diskLevel(data.disk) : "ok";

  return (
    <>
      <h2>{t("Salud")}</h2>
      <p className="muted small">{t("Espacio en disco, estado de la cola y últimos errores.")}</p>
      <ErrorNote error={error} />
      <div className="row">
        <span className="spacer" />
        <button type="button" className="ghost" onClick={load}>{t("Actualizar")}</button>
      </div>
      {!data && !error && <Skeleton lines={4} />}
      {data && (
        <>
          <div className="health-grid">
            <section className="card health-card" aria-labelledby="health-disk">
              <h3 id="health-disk">{t("Espacio en disco")}</h3>
              <p className="health-big">{t("{free} libres de {total}", { free: fmtBytes(data.disk.free), total: fmtBytes(data.disk.total) })}</p>
              <Progress value={diskUsedPercent(data.disk)} />
              {level === "critical" && <p className="error small" role="status">{t("Por debajo del mínimo ({min}): las subidas nuevas se rechazan.", { min: fmtBytes(data.disk.min_free) })}</p>}
              {level === "low" && <p className="error small" role="status">{t("Queda poco espacio libre.")}</p>}
              {level === "ok" && <p className="muted small">{t("Espacio suficiente.")}</p>}
            </section>

            <section className="card health-card" aria-labelledby="health-queue">
              <h3 id="health-queue">{t("Estado de la cola")}</h3>
              <p className="health-big">{data.queue.paused ? t("Cola en pausa.") : t("La cola está en marcha.")}</p>
              <ul className="health-list">
                <li>{t("{n} esperando", { n: data.queue.waiting })}</li>
                <li>{t("Subidas activas: {active} de {limit}", { active: data.queue.active.uploads, limit: data.queue.limits.uploads })}</li>
              </ul>
            </section>

            <section className="card health-card" aria-labelledby="health-jobs">
              <h3 id="health-jobs">{t("Trabajos por estado")}</h3>
              <table className="health-counts">
                <thead className="sr-only"><tr><th scope="col">{t("Estado")}</th><th scope="col">{t("Trabajos")}</th></tr></thead>
                <tbody>
                  {(Object.keys(STATUS_LABELS) as JobStatus[]).map((status) => (
                    <tr key={status}><td>{t(STATUS_LABELS[status])}</td><td>{data.jobs[status] ?? 0}</td></tr>
                  ))}
                </tbody>
              </table>
            </section>
          </div>

          <section className="card" aria-labelledby="health-errors">
            <h3 id="health-errors">{t("Últimos errores")}</h3>
            <h4>{t("Trabajos fallidos")}</h4>
            {data.failed_jobs.length === 0 ? <p className="muted small">{t("Sin errores recientes.")}</p> : (
              <ul className="health-list">
                {data.failed_jobs.map((f) => (
                  <li key={f.job_id}>
                    <span className="small"><Link to={`/jobs/${f.job_id}`}>{t("Trabajo {id}", { id: f.job_id })}</Link> · <span className="muted">{new Date(f.at).toLocaleString()}</span></span>
                    <p className="health-msg small">{f.message}</p>
                  </li>
                ))}
              </ul>
            )}
            {data.log_errors.length > 0 && (
              <>
                <h4>{t("Registro del servidor")}</h4>
                <ul className="health-list">
                  {data.log_errors.map((r, i) => (
                    <li key={`${r.at}-${i}`}>
                      <span className="small muted">{new Date(r.at).toLocaleString()} · {r.logger}</span>
                      <p className="health-msg small">{r.message}</p>
                    </li>
                  ))}
                </ul>
              </>
            )}
          </section>
        </>
      )}
    </>
  );
}

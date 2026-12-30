import { useEffect, useState } from "react";
import { api, type Job } from "./api";
import { TrackerIcon } from "./TrackerIcon";
import { t } from "./i18n";
import "./styles/panels.css";

/** Upload a finished job to more trackers: only the ones chosen here are uploaded to, the release is not prepared again. */
export default function AddTrackers({ job, onAdd }: { job: Job; onAdd: (trackers: string[], review: boolean) => Promise<void> }) {
  const [all, setAll] = useState<string[]>([]);
  const [chosen, setChosen] = useState<string[]>([]);
  const [review, setReview] = useState(true);
  const [busy, setBusy] = useState(false);

  useEffect(() => { api<{ trackers: string[] }>("/jobs/options").then((o) => setAll(o.trackers)).catch(() => setAll([])); }, []);

  const free = all.filter((name) => !job.trackers.includes(name));
  if (job.status !== "done" || !job.release || free.length === 0) return null;

  const toggle = (name: string) => setChosen((cur) => (cur.includes(name) ? cur.filter((n) => n !== name) : [...cur, name]));

  async function go() {
    setBusy(true);
    try {
      await onAdd(chosen, review);
      setChosen([]);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card section addtrackers">
      <h3 className="pnl-mt0">{t("Subir a otro tracker")}</h3>
      <p className="hint pnl-m0">{t("Se usa el mismo release, sin preparar nada otra vez; en los trackers donde ya está no se vuelve a subir.")}</p>
      <div className="chips">
        {free.map((name) => (
          <label key={name} className={`chip${chosen.includes(name) ? " on" : ""}`}>
            <input type="checkbox" checked={chosen.includes(name)} onChange={() => toggle(name)} />
            <TrackerIcon name={name} /> {name}
          </label>
        ))}
      </div>
      <label className="inline small">
        <input type="checkbox" checked={review} onChange={(e) => setReview(e.target.checked)} /> {t("Revisar antes de subir (nombre y descripción de cada tracker)")}
      </label>
      <div className="row pnl-m0">
        <button type="button" disabled={busy || chosen.length === 0} onClick={() => void go()}>
          {busy ? t("Enviando…") : review ? t("Añadir y revisar") : t("Subir ahora")}
        </button>
      </div>
    </section>
  );
}

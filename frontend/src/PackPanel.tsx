import { useState } from "react";
import { api, type Job } from "./api";
import { ErrorNote } from "./components";
import { t } from "./i18n";
import "./styles/panels.css";

/** Review of a pack of several movies or games: its own title and text, and what it contains. The list of titles is built from the files; the
 *  description generated from all this is still editable below. */
export default function PackPanel({ job, onJob }: { job: Job; onJob: (j: Job) => void }) {
  const meta = job.release!.meta;
  const items = meta.pack_items ?? [];
  const noun = meta.kind === "game" ? t("juegos") : t("películas");
  const [title, setTitle] = useState(meta.title);
  const [overview, setOverview] = useState(meta.overview ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const changed = title.trim() !== meta.title || overview.trim() !== (meta.overview ?? "");

  async function save() {
    setBusy(true);
    setError(null);
    try {
      onJob(await api<Job>(`/jobs/${job.id}/pack`, { method: "PUT", json: { title: title.trim(), overview: overview.trim() } }));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="shotpanel" aria-label={t("Pack")}>
      <h4 className="pnl-m0">{t("Pack de {n} {what}", { n: items.length, what: noun })}</h4>
      <label>{t("Título del pack")}
        <input value={title} maxLength={200} onChange={(e) => setTitle(e.target.value)} />
        <span className="hint">{t("Es el nombre que verá el tracker: a partir de él se arma el nombre final del release.")}</span>
      </label>
      <label>{t("Qué es y qué contiene")}
        <textarea rows={4} value={overview} maxLength={4000} onChange={(e) => setOverview(e.target.value)}
                  placeholder={meta.kind === "game" ? t("Ej.: colección de juegos de SNES, ROMs No-Intro verificadas…") : t("Ej.: saga completa en 1080p, ediciones remux…")} />
        <span className="hint">{t("Aparece en la descripción junto a la lista de títulos y las capturas, que se añaden solas.")}</span>
      </label>
      <div className="row pnl-mb0">
        <button type="button" disabled={busy || !changed || title.trim().length < 2} onClick={() => void save()}>
          {busy ? t("Guardando…") : t("Guardar título y descripción")}
        </button>
      </div>
      <ErrorNote error={error} />
      <details>
        <summary>{t("Contenido del pack")} ({items.length})</summary>
        <ol className="small">
          {items.map((i) => <li key={i.path} className="wrap">{i.title || i.path}{i.year ? ` (${i.year})` : ""}{i.platform ? ` · ${i.platform}` : ""} <span className="muted">{i.path}</span></li>)}
        </ol>
      </details>
    </section>
  );
}

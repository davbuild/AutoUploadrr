import { useEffect, useState } from "react";
import { api, type Job } from "./api";
import { t } from "./i18n";
import "./styles/panels.css";

interface Suggestion { path: string; dir: boolean }

/** Point a job at where its files are now (moved by hand, or by Radarr/Sonarr), completing the typed path with what the server has. */
export default function JobPath({ job, onChanged }: { job: Job; onChanged: (job: Job) => void }) {
  const [open, setOpen] = useState(false);
  const [value, setValue] = useState(job.output_path ?? "");
  const [options, setOptions] = useState<Suggestion[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    const timer = setTimeout(() => {
      api<{ items: Suggestion[] }>(`/jobs/paths?q=${encodeURIComponent(value)}`).then((r) => setOptions(r.items)).catch(() => setOptions([]));
    }, 200);
    return () => clearTimeout(timer);
  }, [open, value]);

  async function save() {
    setBusy(true);
    setError(null);
    try {
      onChanged(await api<Job>(`/jobs/${job.id}/path`, { method: "PUT", json: { path: value.trim() } }));
      setOpen(false);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  if (!open) return <button type="button" className="ghost small" onClick={() => setOpen(true)}>{t("Cambiar ruta")}</button>;
  return (
    <div className="form pnl-mt-half">
      <label>{t("Nueva ruta de los archivos")}
        <input value={value} list={`job-path-${job.id}`} onChange={(e) => setValue(e.target.value)} spellCheck={false} autoFocus />
        <datalist id={`job-path-${job.id}`}>{options.map((o) => <option key={o.path} value={o.dir ? `${o.path}/` : o.path} />)}</datalist>
      </label>
      <p className="hint small">{t("Escribe y elige de la lista. Después pulsa Reintentar para seguir desde donde falló.")}</p>
      {error && <div className="notice warn" role="alert">{error}</div>}
      <div className="actions">
        <button type="button" disabled={busy || !value.trim()} onClick={save}>{t("Guardar ruta")}</button>
        <button type="button" className="ghost" disabled={busy} onClick={() => setOpen(false)}>{t("Cancelar")}</button>
      </div>
    </div>
  );
}

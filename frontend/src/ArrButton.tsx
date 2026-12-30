import { useEffect, useState } from "react";
import { api, type Job } from "./api";
import { t } from "./i18n";

interface Added { status: "added" | "exists"; title?: string; link: string; program: "radarr" | "sonarr" | "romm"; scanned?: boolean }

/** Tell Radarr (movies) or Sonarr (series) about a job whose files are there, so their library lists it. Shown only when that program is set up. */
export default function ArrButton({ job }: { job: Job }) {
  const [ready, setReady] = useState<{ radarr: boolean; sonarr: boolean; romm: boolean } | null>(null);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<Added | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    Promise.all([api<{ radarr: boolean; sonarr: boolean }>("/arr/status"), api<{ romm: boolean }>("/romm/status").catch(() => ({ romm: false }))])
      .then(([a, r]) => setReady({ ...a, romm: r.romm })).catch(() => setReady(null));
  }, []);

  const program = job.release?.meta.kind === "game" ? "romm" : job.release?.meta.kind === "movie" ? "radarr" : "sonarr";
  if (!job.release || !ready || !ready[program]) return null;
  const pack = Boolean(job.release.meta.is_pack);
  const name = program === "radarr" ? "Radarr" : program === "romm" ? "RomM" : "Sonarr";

  async function add() {
    setBusy(true);
    setError(null);
    try {
      setDone(await api<Added>(`/${program === "romm" ? "romm" : "arr"}/job/${job.id}`, { method: "POST" }));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card section arrline">
      <button type="button" className="ghost" disabled={busy} onClick={() => void add()}>
        {busy ? t("Avisando…") : t("Añadir a {name}", { name })}
      </button>
      <span className="muted small">{pack ? t("Cada título del pack va a lo suyo: cada película a su carpeta en Radarr y cada juego a la carpeta de su plataforma en RomM.") : program === "romm" ? t("Enlaza el archivo en la biblioteca de RomM y le pide un escaneo; el original se queda donde está.") : t("Lo registra con los archivos donde están; no busca nada.")}</span>
      {done && (
        <span className="ok small" role="status">
          {done.status === "added" ? t("Añadida a {name}.", { name }) : t("{name} ya la tenía; no se ha tocado.", { name })}{" "}
          {done.program === "romm" && done.scanned === false && <>{t("No se pudo pedir el escaneo (¿falta el permiso tasks.run?); RomM lo verá en su próximo escaneo.")}{" "}</>}
          <a href={done.link} target="_blank" rel="noreferrer noopener">{t("Abrir en {name}", { name })}</a>
        </span>
      )}
      {error && <span className="error small" role="alert">{error}</span>}
    </section>
  );
}

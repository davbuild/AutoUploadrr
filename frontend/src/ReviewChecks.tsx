import { useEffect, useState } from "react";
import { api, type Job } from "./api";
import { ErrorNote } from "./components";
import { t } from "./i18n";
import "./styles/panels.css";

interface Payload {
  trackers: { name: string; fields: { label: string; value: string; sent: string }[]; problems: string[] }[];
  options: { types: string[]; sources: string[]; resolutions: string[] };
}
interface Dupe { tracker: string; duplicate: string | null; error: string | null }

interface Props {
  job: Job;
  name: string;
  description: string | null;
  /** Drafts of the per-tracker texts (null = the shared one), so the tracker rules judge what will be sent. */
  descriptions: Record<string, string | null>;
  onJob: (j: Job) => void;
  /** Number of problems across all trackers, so the parent can warn before approving. */
  onProblems: (n: number) => void;
}

/** "What will be sent" panel: the resolved form fields, fixable problems and a duplicate check. */
export default function ReviewChecks({ job, name, description, descriptions, onJob, onProblems }: Props) {
  const descriptionsKey = JSON.stringify(descriptions);
  const meta = job.release!.meta;
  const [data, setData] = useState<Payload | null>(null);
  const [tracker, setTracker] = useState("");
  const [dupes, setDupes] = useState<Dupe[] | null>(null);
  const [checking, setChecking] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const timer = setTimeout(() => {
      api<Payload>(`/jobs/${job.id}/payload`, { method: "POST", json: { name, description, descriptions } })
        .then((d) => {
          setData(d);
          setError(null);
          setTracker((cur) => (d.trackers.some((entry) => entry.name === cur) ? cur : d.trackers[0]?.name ?? ""));
          onProblems(d.trackers.reduce((n, entry) => n + entry.problems.length, 0));
        })
        .catch((e) => setError((e as Error).message));
    }, 350);
    return () => clearTimeout(timer);
    // the release object changes whenever TMDb or the details are corrected; descriptionsKey stands for the map
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [job.id, job.release, name, description, descriptionsKey, onProblems]);

  async function fix(field: "release_type" | "source" | "resolution" | "platform_key", value: string) {
    setError(null);
    try {
      onJob(await api<Job>(`/jobs/${job.id}/meta`, { method: "PUT", json: { [field]: value } }));
      setDupes(null); // the name changed, so an earlier answer no longer applies
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function checkDuplicates() {
    setChecking(true);
    setError(null);
    try {
      setDupes(await api<Dupe[]>(`/jobs/${job.id}/duplicates`, { method: "POST", json: { name, description, descriptions } }));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setChecking(false);
    }
  }

  const current = data?.trackers.find((entry) => entry.name === tracker);
  const select = (label: string, field: "release_type" | "source" | "resolution" | "platform_key", options: string[], value?: string | null) => (
    <label className="small">{label}
      <select value={value ?? ""} onChange={(e) => fix(field, e.target.value)}>
        <option value="">{t("— sin definir —")}</option>
        {options.map((o) => <option key={o} value={o}>{o}</option>)}
      </select>
    </label>
  );

  return (
    <section className="checks" aria-label={t("Lo que se enviará")}>
      <div className="row pnl-mb0">
        <h4 className="pnl-m0">{t("Lo que se enviará")}</h4>
        <span className="spacer" />
        {data && data.trackers.length > 1 && (
          <select value={tracker} onChange={(e) => setTracker(e.target.value)} aria-label={t("Tracker")} className="pnl-w-auto">
            {data.trackers.map((entry) => <option key={entry.name} value={entry.name}>{entry.name}</option>)}
          </select>
        )}
      </div>
      <ErrorNote error={error} />

      {data && (
        meta.kind === "game"
          ? <div className="grid2">{select(t("Tipo en el tracker"), "platform_key", data.options.types, meta.platform_key)}</div>
          : <div className="grid2">
              {select(t("Tipo en el tracker"), "release_type", data.options.types, meta.release_type)}
              {select(t("Fuente (va en el nombre)"), "source", data.options.sources, meta.source)}
              {select(t("Resolución"), "resolution", data.options.resolutions, meta.resolution)}
            </div>
      )}

      {current && current.problems.length > 0 && (
        <div role="alert"><ul className="problems">{current.problems.map((p) => <li key={p}>{t(p)}</li>)}</ul></div>
      )}
      {current && current.problems.length === 0 && <p className="ok small pnl-m0">{t("Sin avisos para")} {current.name}.</p>}

      {current && (
        <details>
          <summary className="small">{t("Ver los campos que recibirá")} {current.name}</summary>
          <table className="fields">
            <tbody>
              {current.fields.map((f) => (
                <tr key={f.label}><th scope="row">{t(f.label)}</th><td>{t(f.value)}</td><td className="muted small"><code>{f.sent}</code></td></tr>
              ))}
            </tbody>
          </table>
        </details>
      )}

      <div className="row pnl-mb0">
        <button type="button" className="ghost" disabled={checking} onClick={checkDuplicates}>
          {checking ? t("Consultando…") : t("Comprobar duplicados")}
        </button>
        <span className="hint">{t("Solo hace búsquedas de lectura en cada tracker.")}</span>
      </div>
      {dupes && (
        <ul className="dupes">
          {dupes.map((d) => (
            <li key={d.tracker} className={d.error ? "bad" : d.duplicate ? "bad" : "ok"}>
              <strong>{d.tracker}</strong>{" "}
              {d.error ? t("no se pudo consultar ({error})", { error: d.error })
                : d.duplicate ? <>{t("posible duplicado:")} <a href={d.duplicate} target="_blank" rel="noreferrer noopener">{d.duplicate}</a></>
                : t("no hay un release con el mismo nombre")}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

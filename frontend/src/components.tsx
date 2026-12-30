import { ACTIVE, type Job, type JobStatus } from "./api";
import { t } from "./i18n";
import "./styles/shared.css";

export const STATUS_LABELS: Record<JobStatus, string> = {
  queued: "En cola",
  processing: "Procesando",
  awaiting_review: "Pendiente de revisión",
  uploading: "Subiendo",
  done: "Completado",
  failed: "Fallido",
  cancelled: "Cancelado",
  already_on_tracker: "Ya está en el tracker",
  discarded: "Descartado",
};

export function StatusBadge({ status }: { status: JobStatus }) {
  const live = ACTIVE.includes(status);
  return <span className={`pill s-${status}${live ? " live" : ""}`}>{t(STATUS_LABELS[status])}</span>;
}

export function Progress({ value }: { value: number }) {
  return (
    <div className="bar" role="progressbar" aria-label={t("Progreso")} aria-valuenow={value} aria-valuemin={0} aria-valuemax={100}>
      <div style={{ width: `${value}%` }} />
    </div>
  );
}

export function ErrorNote({ error }: { error: string | null }) {
  return error ? <p className="error" role="alert">{error}</p> : null;
}

export const shortSource = (s: string) => (s.length > 70 ? `${s.slice(0, 34)}…${s.slice(-32)}` : s);

const baseName = (s: string) => decodeURIComponent(s.split(/[\\/]/).filter(Boolean).pop() ?? s).replace(/\.[a-z0-9]{2,4}$/i, "");

/** Display title: TMDb title (and year) once known, otherwise the file or URL name. */
export function jobTitle(job: Job): string {
  const meta = job.release?.meta;
  if (meta?.title) return meta.year ? `${meta.title} (${meta.year})` : meta.title;
  return baseName(job.source);
}

export const fmtDate = (iso: string) =>
  new Date(iso).toLocaleString("es", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });

export function Poster({ job, className }: { job: Job; className: string }) {
  const url = job.release?.meta.poster_url;
  return url ? (
    <img className={className} src={url} alt="" loading="lazy" referrerPolicy="no-referrer" />
  ) : (
    <div className={`${className} empty`} aria-hidden="true">▶</div>
  );
}

// ---- stepper -------------------------------------------------------------------------------

const STAGE_INDEX: Record<string, number> = { prepare: 1, publish: 3 };

export interface StepView { label: string; state: "done" | "active" | "failed" | "cancelled" | "pending"; skipped: boolean }

function buildSteps(job: Job): StepView[] {
  const labels = ["Cola", "Preparación", "Revisión", "Subida", "Completado"];
  let current: number;
  switch (job.status) {
    case "processing": current = 1; break;
    case "awaiting_review": current = 2; break;
    case "uploading": current = 3; break;
    case "done": current = labels.length; break;
    case "already_on_tracker": case "discarded": current = 3; break;       // stopped at the upload: it was not needed
    case "queued": current = STAGE_INDEX[job.stage] ?? 0; break;
    default: current = STAGE_INDEX[job.stage] ?? 1; // failed / cancelled stop where they were
  }
  return labels.map((label, i) => {
    let state: StepView["state"] = i < current ? "done" : "pending";
    if (i === current) state = job.status === "failed" ? "failed" : (job.status === "cancelled" || job.status === "already_on_tracker" || job.status === "discarded") ? "cancelled" : "active";
    return { label, state, skipped: i === 2 && !job.review };
  });
}

export function Stepper({ job }: { job: Job }) {
  const steps = buildSteps(job);
  return (
    <ol className="stepper ui-stepper" aria-label={t("Progreso del trabajo")}>
      {steps.map((s, i) => (
        <li key={s.label} className={`step ${s.state}${s.skipped ? " skipped" : ""}`} aria-current={s.state === "active" ? "step" : undefined}>
          <span className="dot" aria-hidden="true">{s.state === "done" ? "✓" : s.state === "failed" ? "✕" : i + 1}</span>
          <span className="label">{t(s.label)}{s.skipped ? ` ${t("(omitida)")}` : ""}</span>
        </li>
      ))}
    </ol>
  );
}

/** Grey placeholder bars while something loads, so the page does not jump when the content arrives. */
export function Skeleton({ lines = 3, table = false }: { lines?: number; table?: boolean }) {
  return (
    <div className={`skeleton ${table ? "card" : ""}`} role="status" aria-label={t("Cargando")} aria-busy="true">
      {Array.from({ length: lines }, (_, i) => <div key={i} className="skeleton-line" style={{ width: `${92 - ((i * 17) % 38)}%` }} />)}
    </div>
  );
}

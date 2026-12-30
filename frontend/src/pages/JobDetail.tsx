import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { ACTIVE, api, apiList, downloadTorrent, isFinished, streamJob, type Job, type LogEvent, type SeriesMode } from "../api";
import AddTrackers from "../AddTrackers";
import ArrButton from "../ArrButton";
import JobPath from "../JobPath";
import DescriptionPanel, { draftMap } from "../DescriptionPanel";
import { levelLabel, stageLabel } from "../logLabels";
import PackPanel from "../PackPanel";
import ReviewChecks from "../ReviewChecks";
import ScreenshotsPanel from "../ScreenshotsPanel";
import { SHORTCUT_HELP, neighbors, shortcutFor } from "../shortcuts";
import IgdbFix from "../IgdbFix";
import TmdbFix from "../TmdbFix";
import { t } from "../i18n";
import { ErrorNote, Poster, Progress, Skeleton, StatusBadge, Stepper, STATUS_LABELS, fmtDate, jobTitle } from "../components";
import { TrackerIcon, TrackerNames } from "../TrackerIcon";
import "../styles/jobs.css";

const SERIES_MODES: Record<SeriesMode, string> = {
  auto: "Automático (un pack por temporada)", pack: "Pack completo (un solo torrent)", seasons: "Por temporada", episodes: "Episodios sueltos",
  separate: "Cada película o juego por separado (un torrent cada uno)",
};

const STAGE_TEXT: Record<string, string> = {
  queued: "Esperando turno en la cola",
  processing: "Preparando el release: metadatos, MediaInfo y capturas",
  awaiting_review: "Listo. Revisa el nombre y aprueba para subir",
  uploading: "Subiendo a los trackers",
  done: "Trabajo completado",
  failed: "El trabajo ha fallado",
  cancelled: "Trabajo cancelado",
  already_on_tracker: "Ya está en el tracker: no se ha subido nada",
  discarded: "Variante descartada: no se ha subido a los trackers",
};

export default function JobDetail() {
  const { id } = useParams();
  const jobId = Number(id);
  const nav = useNavigate();
  const [job, setJob] = useState<Job | null>(null);
  const [logs, setLogs] = useState<LogEvent[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [desc, setDesc] = useState<string | null>(null); // null = untouched
  const [overrides, setOverrides] = useState<Record<string, string>>({}); // text written for one tracker only
  const overridesLoaded = useRef(false);
  const [descOpen, setDescOpen] = useState(false);
  const [problems, setProblems] = useState(0);
  const [live, setLive] = useState(false);
  const [reviewIds, setReviewIds] = useState<number[]>([]);   // every job waiting for review, to move between them
  const [help, setHelp] = useState(false);
  const [skipped, setSkipped] = useState<string[]>([]);   // trackers of this job unticked before approving
  const logRef = useRef<HTMLDivElement>(null);
  const closeRef = useRef<HTMLButtonElement>(null);
  const cursor = useRef(0);
  const stop = useRef<() => void>(() => {});

  const close = useCallback(() => nav("/"), [nav]);

  const follow = useCallback(() => {
    stop.current();
    setLive(true);
    stop.current = streamJob(
      jobId,
      {
        onLog: (e) => {
          if (e.id <= cursor.current) return;
          cursor.current = e.id;
          setLogs((l) => [...l, e]);
        },
        onState: setJob,
        onEnd: () => setLive(false),
      },
      cursor.current,
    );
  }, [jobId]);

  useEffect(() => {
    cursor.current = 0;
    setLogs([]);
    setJob(null);
    setName("");
    setDesc(null);
    setOverrides({});
    setSkipped([]);
    overridesLoaded.current = false;
    setDescOpen(false);
    api<Job>(`/jobs/${jobId}`).then(setJob).catch((e) => setError((e as Error).message));
    follow();
    return () => stop.current();
  }, [jobId, follow]);

  // modal behaviour: Esc closes, page behind does not scroll, focus lands on the close button
  useEffect(() => {
    document.body.classList.add("modal-open");
    closeRef.current?.focus();
    return () => document.body.classList.remove("modal-open");
  }, []);

  const status = job?.status;
  useEffect(() => {   // the review queue, refreshed whenever this job changes state (approved, cancelled...)
    apiList<Job>("/jobs?status=awaiting_review&limit=100").then((r) => setReviewIds(r.items.map((j) => j.id).sort((a, b) => a - b))).catch(() => setReviewIds([]));
  }, [jobId, status]);

  const around = neighbors(reviewIds, jobId);
  const go = useCallback((id: number | null) => { if (id !== null) nav(`/jobs/${id}`); }, [nav]);

  useEffect(() => {
    if (job?.release && !name) setName(job.release.name);
  }, [job, name]);

  useEffect(() => {   // start from the texts already saved for individual trackers, once
    if (job?.release && !overridesLoaded.current) {
      overridesLoaded.current = true;
      setOverrides(job.release.description_overrides ?? {});
    }
  }, [job]);

  useEffect(() => {
    const el = logRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [logs]);

  async function act(path: string, body?: unknown) {
    setError(null);
    try {
      setJob(await api<Job>(`/jobs/${jobId}/${path}`, { method: "POST", json: body ?? {} }));
      follow(); // the stream ends when a job finishes; reattach after retry/approve
    } catch (e) {
      setError((e as Error).message);
    }
  }

  function approve() {
    if (!job?.release || job.status !== "awaiting_review") return;
    if (problems > 0 && !confirm(t("Hay {problems} aviso(s) sin resolver en «Lo que se enviará». ¿Subir de todos modos?", { problems }))) return;
    const packWarnings = job.release.warnings ?? [];
    if (packWarnings.length > 0 && !confirm(`${packWarnings.join("\n")}\n\n${t("¿Subir el pack de todos modos?")}`)) return;
    const chosen = job.trackers.filter((n) => !skipped.includes(n));
    if (chosen.length === 0) { setError(t("Elige al menos un tracker")); return; }
    void act("approve", {
      name: name !== job.release.name ? name : null,
      description: desc,
      descriptions: draftMap(chosen, overrides),
      ...(chosen.length < job.trackers.length ? { trackers: chosen } : {}),
    });
  }

  // keyboard: written against the latest state through a ref, so the listener is added once
  const handlers = useRef({ approve, go, around, help });
  handlers.current = { approve, go, around, help };
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") { if (handlers.current.help) setHelp(false); else close(); return; }
      const action = shortcutFor(e);
      if (!action) return;
      const h = handlers.current;
      if (action === "approve") { e.preventDefault(); h.approve(); }
      else if (action === "next") h.go(h.around.next);
      else if (action === "prev") h.go(h.around.prev);
      else setHelp((v) => !v);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [close]);

  async function setPriority(priority: number) {
    setError(null);
    try { setJob(await api<Job>(`/jobs/${jobId}/priority`, { method: "PUT", json: { priority } })); }
    catch (e) { setError((e as Error).message); }
  }

  async function remove() {
    if (!confirm(t("¿Borrar este job y su historial?"))) return;
    try {
      await api(`/jobs/${jobId}`, { method: "DELETE" });
      close();
    } catch (e) {
      setError((e as Error).message);
    }
  }

  const lastInfo = [...logs].reverse().find((l) => l.level !== "error" && l.message.trim());
  const banner = job
    ? job.status === "failed" && job.error
      ? { tone: "bad", text: job.error }
      : { tone: job.status === "done" ? "ok" : job.status === "awaiting_review" ? "warn" : "", text: lastInfo ? t(lastInfo.message) : t(STAGE_TEXT[job.status]) }
    : null;

  return (
    <div className="overlay" onMouseDown={(e) => e.target === e.currentTarget && close()}>
      <div className="modal" role="dialog" aria-modal="true" aria-labelledby="job-title">
        {help && (
          <div className="helpbox" role="dialog" aria-label={t("Atajos de teclado")}>
            <strong>{t("Atajos de teclado")}</strong>
            <dl>{SHORTCUT_HELP.map(([k, what]) => <div key={k}><dt><kbd>{t(k)}</kbd></dt><dd>{t(what)}</dd></div>)}</dl>
            <p className="hint">{t("Las letras solo funcionan cuando no estás escribiendo en un campo.")}</p>
            <button type="button" className="ghost" onClick={() => setHelp(false)}>{t("Cerrar")}</button>
          </div>
        )}
        <button ref={closeRef} className="ghost modal-close" onClick={close} aria-label={t("Cerrar")}>✕</button>

        {!job ? (
          error ? <ErrorNote error={error} /> : <Skeleton lines={5} />
        ) : (
          <>
            <header className="job-head">
              <Poster job={job} className="poster" />
              <div>
                <div className="eyebrow">
                  {t("Detalle del trabajo #")}{job.id}
                  {job.status === "awaiting_review" && around.total > 1 && around.position > 0 && (
                    <span className="reviewnav">
                      <button type="button" className="ghost" disabled={around.prev === null} onClick={() => go(around.prev)} aria-label={t("Trabajo anterior en revisión")} title="K">‹</button>
                      {around.position} de {around.total} en revisión
                      <button type="button" className="ghost" disabled={around.next === null} onClick={() => go(around.next)} aria-label={t("Siguiente trabajo en revisión")} title="J">›</button>
                    </span>
                  )}
                </div>
                <h2 id="job-title">{jobTitle(job)}</h2>
                <StatusBadge status={job.status} />
                {job.dry_run && <span className="tag">{t("dry-run")}</span>}
              </div>
              <div className="actions">
                {!isFinished(job.status) && (
                  <label className="inline small" title={t("Orden en la cola: los de prioridad alta empiezan antes")}>{t("Prioridad")}
                    <select value={job.priority} onChange={(e) => setPriority(Number(e.target.value))} className="job-auto">
                      <option value={1}>{t("Alta")}</option><option value={0}>{t("Normal")}</option><option value={-1}>{t("Baja")}</option>
                    </select>
                  </label>
                )}
                {!isFinished(job.status) && <button className="ghost" onClick={() => act("cancel")}>{t("Cancelar")}</button>}
                {(job.status === "failed" || job.status === "cancelled") && <button onClick={() => act("retry")}>{t("Reintentar")}</button>}
                {(job.status === "already_on_tracker" || job.status === "discarded") && <button onClick={() => act("retry")}>{t("Subir de todos modos")}</button>}
                {job.status === "done" && job.results.some((r) => !r.ok) && (
                  <button onClick={() => act("retry")} title={t("Solo se repiten los trackers que fallaron")}>{t("Reintentar los fallidos")}</button>
                )}
                {job.status === "done" && job.release && (
                  <button className="ghost" title={t("Sube otra vez a todos los trackers, también a los que ya funcionaron")}
                    onClick={() => confirm(t("¿Volver a subir a todos los trackers? Si ya está en alguno, ese tracker lo rechazará como duplicado.")) && act("retry", { again: true })}>{t("Subir de nuevo")}</button>
                )}
                {isFinished(job.status) && <button className="ghost danger" onClick={remove}>{t("Borrar")}</button>}
              </div>
            </header>

            <Stepper job={job} />

            {banner && <div className={`banner ${banner.tone}`} role="status">{banner.text}</div>}
            {ACTIVE.includes(job.status) && job.progress > 0 && job.progress < 100 && (
              <div className="section"><Progress value={job.progress} /></div>
            )}
            <ErrorNote error={error} />

            <dl className="meta">
              <div><dt>{t("Creado")}</dt><dd>{fmtDate(job.created_at)}</dd></div>
              <div><dt>{t("Última actividad")}</dt><dd>{fmtDate(job.updated_at)}</dd></div>
              <div><dt>{t("Entorno")}</dt><dd>{job.dry_run ? "Prueba (dry-run)" : t("Producción")}</dd></div>
              {job.series_mode && job.series_mode !== "auto" && <div><dt>{t("Serie")}</dt><dd>{t(SERIES_MODES[job.series_mode])}</dd></div>}
              <div><dt>{t("Trackers")}</dt><dd><TrackerNames names={job.trackers} />{job.anonymous && t(" · anónimo")}</dd></div>
              <div><dt>{t("Origen")}</dt><dd className="wrap small">{job.source}</dd></div>
              {job.output_path && <div><dt>{t("Archivos")}</dt><dd className="wrap small">{job.output_path}</dd></div>}
            </dl>

            {job.output_path && !ACTIVE.includes(job.status) && <JobPath key={job.output_path} job={job} onChanged={setJob} />}


            {job.status === "awaiting_review" && job.release && (
              <section className="card form section">
                <h3 className="job-heading-first">{t("Revisión")}</h3>
                {(job.release.warnings ?? []).length > 0 && (
                  <div className="notice warn" role="alert">
                    <strong>{t("Revisa el contenido:")}</strong>
                    <ul>{job.release.warnings!.map((w) => <li key={w}>{w}</li>)}</ul>
                  </div>
                )}
                {job.release.meta.is_pack
                  ? <PackPanel job={job} onJob={(j) => { setJob(j); setName(j.release?.name ?? ""); setDesc(null); }} />
                  : job.release.meta.kind === "game"
                  ? <IgdbFix job={job} onFixed={(j) => { setJob(j); setName(j.release?.name ?? ""); setDesc(null); }} />
                  : <TmdbFix job={job} onFixed={(j) => { setJob(j); setName(j.release?.name ?? ""); setDesc(null); }} />}
                <ScreenshotsPanel job={job} onJob={(j) => { setJob(j); }} />
                <ReviewChecks job={job} name={name || job.release.name} description={desc}
                              descriptions={draftMap(job.trackers, overrides)} onProblems={setProblems}
                              onJob={(j) => { setJob(j); setName(j.release?.name ?? ""); }} />
                <label>{t("Nombre final del release")}
                  <input value={name} onChange={(e) => setName(e.target.value)} />
                  <span className="hint">{t("Aquí va con puntos; cada tracker configurado «Con espacios» lo recibe ya cambiado (míralo en «Nombre» de la comprobación de arriba).")}</span>
                </label>
                <DescriptionPanel jobId={job.id} releaseName={name || job.release.name} trackers={job.trackers}
                                  value={desc} onValue={setDesc} overrides={overrides} onOverrides={setOverrides} editable />
                <div className="row job-row-flush">
                  {(job.adding ?? job.trackers).length > 1 && (
                    <details className="trackerpick">
                      <summary>{t("Subir a")}: {(job.adding ?? job.trackers).filter((n) => !skipped.includes(n)).join(", ") || "—"}</summary>
                      {(job.adding ?? job.trackers).map((n) => (
                        <label key={n} className="inline">
                          <input type="checkbox" checked={!skipped.includes(n)}
                                 onChange={() => setSkipped((s) => s.includes(n) ? s.filter((x) => x !== n) : [...s, n])} /> <TrackerIcon name={n} />{n}
                        </label>
                      ))}
                    </details>
                  )}
                  <button onClick={approve} title={t("Ctrl + Intro")}>{t("Aprobar y subir")}</button>
                  <button className="ghost" onClick={() => act("cancel")}>{t("Descartar")}</button>
                  <span className="spacer" />
                  <button type="button" className="ghost" onClick={() => setHelp(true)} aria-label={t("Atajos de teclado")} title={t("Atajos de teclado (?)")}>⌨</button>
                </div>
              </section>
            )}

            {job.release && job.status !== "awaiting_review" && (
              <details className="section" onToggle={(e) => setDescOpen((e.currentTarget as HTMLDetailsElement).open)}>
                <summary>{t("Descripción publicada")}</summary>
                {descOpen && (
                  <DescriptionPanel jobId={job.id} releaseName={job.release.name} trackers={job.trackers} value={null}
                                    onValue={() => {}} overrides={{}} onOverrides={() => {}} editable={false} />
                )}
              </details>
            )}

            {job.release && (
              <details className="section" open={job.status === "awaiting_review"}>
                <summary>{t("Release preparado:")} <strong>{job.release.name}</strong></summary>
                {job.release.screenshot_urls.length > 0 && (
                  <div className="shots">{job.release.screenshot_urls.map((u) => <img key={u} src={u} alt={t("captura")} loading="lazy" />)}</div>
                )}
                {job.release.mediainfo_text.trim() !== "" && <pre className="mediainfo" tabIndex={0}>{job.release.mediainfo_text}</pre>}
              </details>
            )}

            <ArrButton job={job} />

            <AddTrackers job={job} onAdd={(trackers, review) => act("trackers", { trackers, review })} />

            {job.results.length > 0 && (
              <section className="card section">
                <h3 className="job-heading-first">{t("Resultados")}</h3>
                <ul className="results">
                  {job.results.map((r) => (
                    <li key={r.tracker} className={r.ok ? "ok" : r.existing ? "warn" : "bad"}>
                      <strong>{r.tracker}</strong>{" "}
                      {r.existing && <>{t("Ya está en el tracker")}: </>}
                      {r.ok || r.existing ? (r.url ? <a href={r.url} target="_blank" rel="noreferrer noopener">{r.url}</a> : r.error ?? (r.existing ? "" : "OK")) : r.error}{" "}
                      {!r.existing && (
                        <button type="button" className="ghost small" onClick={() => downloadTorrent(job.id, r.tracker).catch((e) => setError((e as Error).message))}>
                          {t("Descargar .torrent")}
                        </button>
                      )}
                    </li>
                  ))}
                </ul>
              </section>
            )}

            <div className="log-head">
              <h3>{t("Registro de actividad")}</h3>
              <span className="spacer" />
              {live && <span className="live-note">{t("Actualización automática")}</span>}
            </div>
            <div className="log" ref={logRef} role="log" aria-live="off" aria-label={t("Registro de actividad")}>
              {logs.length === 0 ? (
                <div className="log-empty">{t("Sin eventos todavía…")}</div>
              ) : (
                logs.map((e) => (
                  <div key={e.id} className={`log-line l-${e.level}`}>
                    <time dateTime={e.at}>{fmtDate(e.at)}</time>
                    <span className="lvl">{levelLabel(e.level)}</span>
                    <span className="msg">{e.stage ? `[${stageLabel(e.stage)}] ` : ""}{t(e.message)}</span>
                  </div>
                ))
              )}
            </div>
            <p className="hint job-mt10">{t("Estado actual:")} {t(STATUS_LABELS[job.status])}</p>
          </>
        )}
      </div>
    </div>
  );
}

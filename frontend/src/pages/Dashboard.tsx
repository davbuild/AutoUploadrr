import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ACTIVE, api, apiList, fmtBytes, type BatchResult, type DuplicateGroup, type Job, type QueueState, type Stats } from "../api";
import { useAuth } from "../auth";
import { t } from "../i18n";
import StatsPanel from "../StatsPanel";
import { useToast } from "../toast";
import { summarize, toggled, togglePage, type BatchAction } from "../batch";
import { Poster, Progress, Skeleton, StatusBadge, fmtDate, jobTitle, shortSource } from "../components";
import { PAGE_SIZE, clampOffset, pageInfo } from "../paging";
import { TrackerNames } from "../TrackerIcon";
import "../styles/jobs.css";

export default function Dashboard() {
  const [jobs, setJobs] = useState<Job[]>([]);
  const [total, setTotal] = useState(0);
  const { user } = useAuth();
  const [stats, setStats] = useState<Stats | null>(null);
  const [queue, setQueue] = useState<QueueState | null>(null);
  const [filter, setFilter] = useState("");
  const [text, setText] = useState("");     // what is typed
  const [query, setQuery] = useState("");   // what is searched, a moment after typing stops
  const [offset, setOffset] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const toast = useToast();
  const [loaded, setLoaded] = useState(false);
  const [statsOpen, setStatsOpen] = useState(false);
  const [batchBusy, setBatchBusy] = useState(false);
  const [batchPriority, setBatchPriority] = useState("1");
  const [duplicates, setDuplicates] = useState<DuplicateGroup[] | null>(null);
  const [dupBusy, setDupBusy] = useState(false);

  useEffect(() => {
    const timer = setTimeout(() => { setQuery(text.trim()); setOffset(0); }, 300);
    return () => clearTimeout(timer);
  }, [text]);

  const load = useCallback(async () => {
    try {
      const params = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String(offset) });
      if (filter) params.set("status", filter);
      if (query) params.set("q", query);
      const [list, s, q] = await Promise.all([apiList<Job>(`/jobs?${params}`), api<Stats>("/stats"), api<QueueState>("/queue")]);
      const fixed = clampOffset(offset, list.total);
      if (fixed !== offset) { setOffset(fixed); return; }   // this page vanished; the next load shows the last one
      setJobs(list.items);
      setTotal(list.total);
      setStats(s);
      setLoaded(true);
      setQueue(q);
      setError(null);
    } catch (e) {
      setError((e as Error).message);
    }
  }, [filter, query, offset]);

  useEffect(() => { setSelected(new Set()); }, [filter, query, offset]);   // a selection belongs to the page it was made on

  async function runBatch(action: BatchAction) {
    const ids = [...selected];
    if (action === "delete" && !confirm(t("¿Borrar {n} trabajo(s) y su historial? Los vídeos no se tocan.", { n: ids.length }))) return;
    if (action === "approve" && !confirm(t("¿Aprobar y subir {n} trabajo(s) tal como están, sin revisarlos uno a uno?", { n: ids.length }))) return;
    if (action === "cancel" && !confirm(t("¿Cancelar {n} trabajo(s)?", { n: ids.length }))) return;
    setBatchBusy(true);
    try {
      const result = await api<BatchResult>("/jobs/batch", {
        method: "POST", json: { ids, action, ...(action === "priority" ? { priority: Number(batchPriority) } : {}) } });
      const outcome = summarize(action, result);
      (outcome.ok ? toast.ok : toast.error)(outcome.text);
      setSelected(new Set(result.results.filter((r) => !r.ok).map((r) => r.id)));    // keep the ones that did not go through
      load();
    } catch (e) { toast.error((e as Error).message); }
    finally { setBatchBusy(false); }
  }

  async function checkDuplicates() {
    setDupBusy(true);
    try {
      const found = await api<DuplicateGroup[]>("/jobs/duplicates");
      setDuplicates(found);
      if (found.length === 0) toast.ok(t("No hay trabajos duplicados."));
    } catch (e) { toast.error((e as Error).message); }
    finally { setDupBusy(false); }
  }

  /** Select every job of each group but the oldest, so the batch bar can cancel or delete them. */
  function selectExtras() {
    setSelected(new Set((duplicates ?? []).flatMap((g) => g.jobs.slice(1).map((j) => j.id))));
  }

  async function toggleQueue(action: "pause" | "resume") {
    try { setQueue(await api<QueueState>(`/queue/${action}`, { method: "POST" })); } catch (e) { setError((e as Error).message); }
  }

  useEffect(() => {
    load();
    const timer = setInterval(load, 3000);
    return () => clearInterval(timer);
  }, [load]);

  const active = stats ? ACTIVE.reduce((n, s) => n + stats.jobs[s], 0) : 0;
  const used = stats ? stats.disk.total - stats.disk.free : 0;
  const page = pageInfo(offset, jobs.length, total);
  const filtered = Boolean(filter || query);

  return (
    <>
      <h2>{t("Panel")}</h2>
      {error && <p className="error">{error}</p>}
      {queue && queue.paused && (
        <div className="notice warn" role="status">
          <><strong>{t("Cola en pausa.")}</strong> {t("Los trabajos en curso terminan; los demás esperan ({n}).", { n: queue.waiting })}{" "}</>
          {user?.role === "admin" && <button type="button" className="ghost" onClick={() => toggleQueue("resume")}>{t("Reanudar")}</button>}
        </div>
      )}
      {queue && !queue.paused && user?.role === "admin" && (
        <p className="small job-toolbar">
          <button type="button" className="ghost" onClick={() => toggleQueue("pause")} title={t("Deja de empezar trabajos; los que están en curso terminan")}>{t("Pausar la cola")}</button>
        </p>
      )}
      <section className="tiles">
        <div className="card tile"><span className="muted small">{t("Activos")}</span><strong>{active}</strong></div>
        <div className="card tile"><span className="muted small">{t("Pendientes de revisión")}</span><strong>{stats?.jobs.awaiting_review ?? "–"}</strong></div>
        <div className="card tile"><span className="muted small">{t("Completados")}</span><strong>{stats?.jobs.done ?? "–"}</strong></div>
        <div className="card tile"><span className="muted small">{t("Fallidos")}</span><strong>{stats?.jobs.failed ?? "–"}</strong></div>
        <div className="card tile wide">
          <span className="muted small">{t("Disco libre")}</span>
          <strong>{stats ? fmtBytes(stats.disk.free) : "–"}</strong>
          {stats && <Progress value={Math.round((used / stats.disk.total) * 100)} />}
          {stats && stats.disk.min_free > 0 && stats.disk.free < stats.disk.min_free && (
            <span className="error small">{t("Por debajo del mínimo ({min}): las subidas nuevas se rechazan.", { min: fmtBytes(stats.disk.min_free) })}</span>)}
        </div>
      </section>

      <details className="card statscard" onToggle={(e) => setStatsOpen((e.currentTarget as HTMLDetailsElement).open)}>
        <summary>{t("Estadísticas")}</summary>
        {statsOpen && <StatsPanel />}
      </details>

      <div className="row">
        <h3>{t("Jobs")}</h3>
        <span className="spacer" />
        <input type="search" value={text} onChange={(e) => setText(e.target.value)} placeholder={t("Buscar por nombre, origen o #número")}
               aria-label={t("Buscar trabajos")} className="job-search" />
        <select value={filter} onChange={(e) => { setFilter(e.target.value); setOffset(0); }} aria-label={t("Filtrar por estado")} className="job-auto">
          <option value="">{t("Todos")}</option>
          <option value="awaiting_review">{t("Pendientes de revisión")}</option>
          <option value="uploading">{t("Subiendo")}</option>
          <option value="done">{t("Completados")}</option>
          <option value="failed">{t("Fallidos")}</option>
          <option value="cancelled">{t("Cancelados")}</option>
          <option value="already_on_tracker">{t("Ya están en el tracker")}</option>
          <option value="discarded">{t("Descartados (variantes)")}</option>
        </select>
        <button type="button" className="ghost" disabled={dupBusy} onClick={checkDuplicates}
                title={t("Busca trabajos con el mismo origen y las mismas opciones")}>{t("Buscar duplicados")}</button>
        <Link className="btn" to="/jobs/new">{t("Nuevo job")}</Link>
      </div>

      {duplicates && duplicates.length > 0 && (
        <div className="notice warn" role="status">
          <div className="row">
            <strong>{t("{n} grupo(s) de trabajos duplicados", { n: duplicates.length })}</strong>
            <span className="spacer" />
            <button type="button" className="ghost" onClick={selectExtras}>{t("Seleccionar los repetidos")}</button>
            <button type="button" className="ghost" onClick={() => setDuplicates(null)}>{t("Cerrar")}</button>
          </div>
          <ul className="small">
            {duplicates.map((g) => (
              <li key={g.jobs[0].id} title={g.source}>
                {shortSource(g.source)}: {g.jobs.map((j, i) => (
                  <span key={j.id}>{i > 0 && ", "}<Link to={`/jobs/${j.id}`}>#{j.id}</Link></span>
                ))}
              </li>
            ))}
          </ul>
        </div>
      )}

      {!loaded ? (
        <Skeleton lines={5} table />
      ) : jobs.length === 0 ? (
        filtered ? (
          <p className="muted">{t("Ningún trabajo coincide.")} <button className="ghost" onClick={() => { setText(""); setQuery(""); setFilter(""); setOffset(0); }}>{t("Quitar filtros")}</button></p>
        ) : (
          <p className="muted">{t("No hay jobs todavía.")}</p>
        )
      ) : (
        <>
          {selected.size > 0 && (
            <div className="batchbar" role="region" aria-label={t("Acciones sobre los seleccionados")}>
              <strong>{t("{n} seleccionado(s)", { n: selected.size })}</strong>
              <span className="spacer" />
              <button type="button" disabled={batchBusy} onClick={() => runBatch("approve")}
                      title={t("Aprueba y sube los seleccionados que están pendientes de revisión, tal como están")}>{t("Aprobar")}</button>
              <button type="button" className="ghost" disabled={batchBusy} onClick={() => runBatch("retry")}>{t("Reintentar")}</button>
              <button type="button" className="ghost" disabled={batchBusy} onClick={() => runBatch("cancel")}>{t("Cancelar")}</button>
              <span className="batchprio">
                <select value={batchPriority} onChange={(e) => setBatchPriority(e.target.value)} aria-label={t("Prioridad")} className="job-auto">
                  <option value="1">{t("Prioridad alta")}</option><option value="0">{t("Prioridad normal")}</option><option value="-1">{t("Prioridad baja")}</option>
                </select>
                <button type="button" className="ghost" disabled={batchBusy} onClick={() => runBatch("priority")}>{t("Aplicar")}</button>
              </span>
              <button type="button" className="ghost danger" disabled={batchBusy} onClick={() => runBatch("delete")}>{t("Borrar")}</button>
              <button type="button" className="ghost" onClick={() => setSelected(new Set())}>{t("Quitar selección")}</button>
            </div>
          )}
          <div className="card table-wrap">
            <table>
              <thead><tr><th className="selcol"><input type="checkbox" aria-label={t("Seleccionar todos los de esta página")}
                checked={jobs.length > 0 && jobs.every((j) => selected.has(j.id))} onChange={() => setSelected(togglePage(selected, jobs.map((j) => j.id)))} /></th><th>{t("Trabajo")}</th><th>{t("Estado")}</th><th className="hide-sm">{t("Progreso")}</th><th className="hide-sm">{t("Trackers")}</th><th className="hide-sm">{t("Creado")}</th></tr></thead>
              <tbody>
                {jobs.map((j) => (
                  <tr key={j.id} className={selected.has(j.id) ? "selected" : ""}>
                    <td className="selcol"><input type="checkbox" aria-label={t("Seleccionar el trabajo #{id}", { id: j.id })} checked={selected.has(j.id)} onChange={() => setSelected(toggled(selected, j.id))} /></td>
                    <td>
                      <div className="jobcell">
                        <Poster job={j} className="thumb" />
                        <div className="job-min0">
                          <Link to={`/jobs/${j.id}`}>{jobTitle(j)}</Link>
                          {j.dry_run && <span className="tag">dry-run</span>}
                          <div className="small muted" title={j.source}>#{j.id} · {shortSource(j.release?.name ?? j.source)}</div>
                        </div>
                      </div>
                    </td>
                    <td>
                      <StatusBadge status={j.status} />
                      {j.status === "already_on_tracker" && j.results.filter((r) => r.existing && r.url).map((r) => (
                        <div key={r.tracker} className="small"><a href={r.url ?? undefined} target="_blank" rel="noreferrer noopener">{t("Ver en {tracker}", { tracker: r.tracker })}</a></div>
                      ))}
                    </td>
                    <td className="hide-sm job-col-progress">{ACTIVE.includes(j.status) ? <Progress value={j.progress} /> : ""}</td>
                    <td className="small hide-sm"><TrackerNames names={j.trackers} /></td>
                    <td className="small muted hide-sm">{fmtDate(j.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <nav className="row pager" aria-label={t("Paginación")}>
            <span className="muted small">
              {filtered ? t("{first}–{last} de {total} coincidencias", { first: page.first, last: page.last, total }) : t("{first}–{last} de {total}", { first: page.first, last: page.last, total })}
            </span>
            <span className="spacer" />
            <button className="ghost" disabled={!page.hasPrev} onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}>{t("← Anteriores")}</button>
            <button className="ghost" disabled={!page.hasNext} onClick={() => setOffset(offset + PAGE_SIZE)}>{t("Siguientes →")}</button>
          </nav>
        </>
      )}
    </>
  );
}

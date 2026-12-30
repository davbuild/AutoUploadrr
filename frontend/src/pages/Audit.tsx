import { useCallback, useEffect, useState } from "react";
import { apiList, type AuditRow } from "../api";
import { ErrorNote } from "../components";
import { PAGE_SIZE, clampOffset, pageInfo } from "../paging";
import { t } from "../i18n";
import "../styles/account.css";

const GROUPS: [string, string][] = [
  ["", "Todo"], ["login", "Accesos"], ["job", "Trabajos"], ["settings", "Ajustes"], ["tracker", "Trackers"],
  ["user", "Usuarios"], ["2fa", "Doble factor"], ["token", "Tokens"], ["queue", "Cola"], ["backup", "Copias"],
];

const LABELS: Record<string, string> = {
  "login.ok": "Acceso", "login.failed": "Acceso fallido", "login.code_failed": "Código incorrecto", "login.locked": "Cuenta bloqueada",
  "password.change": "Cambio de contraseña", "2fa.enable": "Doble factor activado", "2fa.disable": "Doble factor desactivado", "2fa.reset": "Doble factor quitado",
  "user.create": "Usuario creado", "user.delete": "Usuario eliminado", "user.password_reset": "Contraseña restablecida",
  "token.create": "Token creado", "token.revoke": "Token revocado",
  "job.create": "Trabajo creado", "job.approve": "Trabajo aprobado", "job.upload": "Subida", "job.cancel": "Trabajo cancelado",
  "job.retry": "Reintento", "job.delete": "Trabajo borrado", "settings.update": "Ajustes cambiados", "settings.import": "Config importada",
  "tracker.create": "Tracker añadido", "tracker.update": "Tracker editado", "tracker.delete": "Tracker eliminado",
  "queue.pause": "Cola en pausa", "queue.resume": "Cola reanudada", "backup.create": "Copia creada", "backup.delete": "Copia borrada",
  "history.purge": "Historial limpiado", "orphans.delete": "Restos borrados",
  "arr.add": "Título registrado en Radarr/Sonarr", "push.subscribe": "Avisos push activados", "push.unsubscribe": "Avisos push desactivados", "session.revoke": "Sesión cerrada", "session.revoke_others": "Sesiones cerradas",
};

const BAD = new Set(["login.failed", "login.code_failed", "login.locked"]);

export default function Audit() {
  const [rows, setRows] = useState<AuditRow[]>([]);
  const [total, setTotal] = useState(0);
  const [group, setGroup] = useState("");
  const [text, setText] = useState("");
  const [query, setQuery] = useState("");
  const [offset, setOffset] = useState(0);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const entry = setTimeout(() => { setQuery(text.trim()); setOffset(0); }, 300);
    return () => clearTimeout(entry);
  }, [text]);

  const load = useCallback(async () => {
    try {
      const params = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String(offset) });
      if (group) params.set("action", group);
      if (query) params.set("q", query);
      const list = await apiList<AuditRow>(`/audit?${params}`);
      const fixed = clampOffset(offset, list.total);
      if (fixed !== offset) { setOffset(fixed); return; }
      setRows(list.items); setTotal(list.total); setError(null);
    } catch (e) { setError((e as Error).message); }
  }, [group, query, offset]);
  useEffect(() => { load(); }, [load]);

  const page = pageInfo(offset, rows.length, total);

  return (
    <>
      <h2>{t("Auditoría")}</h2>
      <p className="muted small">{t("Quién hizo qué: accesos, aprobaciones y subidas, cambios de ajustes, cuentas y tokens. Se guardan 365 días; nunca incluyen contraseñas ni claves.")}</p>
      <ErrorNote error={error} />
      <div className="row">
        <select value={group} onChange={(e) => { setGroup(e.target.value); setOffset(0); }} aria-label={t("Tipo de evento")} className="acc-w-auto">
          {GROUPS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select>
        <input type="search" value={text} onChange={(e) => setText(e.target.value)} placeholder={t("Buscar por usuario, objeto, detalle o IP")}
               aria-label={t("Buscar en la auditoría")} className="acc-search" />
        <span className="spacer" />
        <button type="button" className="ghost" onClick={load}>{t("Actualizar")}</button>
      </div>
      <div className="card table-wrap">
        <table>
          <thead><tr><th>{t("Cuándo")}</th><th>{t("Quién")}</th><th>{t("Qué")}</th><th>{t("Sobre")}</th><th>{t("Detalle")}</th><th>IP</th></tr></thead>
          <tbody>
            {rows.length === 0 && <tr><td colSpan={6} className="muted">{t("Nada que mostrar.")}</td></tr>}
            {rows.map((r) => (
              <tr key={r.id}>
                <td className="small acc-nowrap">{new Date(r.at).toLocaleString()}</td>
                <td className="small">{r.user}</td>
                <td><span className={BAD.has(r.action) ? "error small" : "small"}>{LABELS[r.action] ? t(LABELS[r.action]) : r.action}</span></td>
                <td className="small">{r.target}</td>
                <td className="small acc-break">{r.detail}</td>
                <td className="small">{r.ip}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {total > 0 && (
        <div className="row">
          <span className="muted small">{page.first}–{page.last} de {total}</span>
          <span className="spacer" />
          <button className="ghost" disabled={!page.hasPrev} onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}>{t("← Anteriores")}</button>
          <button className="ghost" disabled={!page.hasNext} onClick={() => setOffset(offset + PAGE_SIZE)}>{t("Siguientes →")}</button>
        </div>
      )}
    </>
  );
}

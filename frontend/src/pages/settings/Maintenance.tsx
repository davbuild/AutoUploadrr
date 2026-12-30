import { useCallback, useEffect, useState } from "react";
import { ApiError, api, downloadFile, fmtBytes, type Backup, type BackupListing, type ServerLogLine, type DiagnosticItem, type Leftover } from "../../api";
import { useToast } from "../../toast";
import { t } from "../../i18n";

// ---- leftover job folders ----------------------------------------------------------------------------------

const leftoverKey = (o: Leftover) => `${o.kind}:${o.name}`;

export function Leftovers() {
  const [items, setItems] = useState<Leftover[] | null>(null);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);

  async function scan() {
    setBusy(true); setMsg(null);
    try {
      const r = await api<{ items: Leftover[] }>("/settings/orphans");
      setItems(r.items);
      setPicked(new Set(r.items.filter((o) => o.kind === "work").map(leftoverKey)));   // scratch files are safe to tick; media folders are the user's call
    } catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
    finally { setBusy(false); }
  }

  async function remove() {
    const chosen = (items ?? []).filter((o) => picked.has(leftoverKey(o)));
    if (chosen.length === 0) return;
    const size = chosen.reduce((n, o) => n + o.size, 0);
    if (!confirm(t("¿Borrar {n} carpeta(s) ({size})? Si alguna la está sembrando qBittorrent, dejará de poder hacerlo. No se puede deshacer.", { n: chosen.length, size: fmtBytes(size) }))) return;
    setBusy(true); setMsg(null);
    try {
      const r = await api<{ deleted: unknown[]; skipped: unknown[]; freed: number }>("/settings/orphans/delete", {
        method: "POST", json: { items: chosen.map((o) => ({ kind: o.kind, name: o.name })) } });
      setMsg({ ok: true, text: `Borradas ${r.deleted.length} carpeta(s), ${fmtBytes(r.freed)} liberados.${r.skipped.length ? ` ${r.skipped.length} omitida(s).` : ""}` });
      const left = await api<{ items: Leftover[] }>("/settings/orphans");
      setItems(left.items); setPicked(new Set());
    } catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
    finally { setBusy(false); }
  }

  const toggle = (o: Leftover) => setPicked((cur) => { const n = new Set(cur); const k = leftoverKey(o); n.has(k) ? n.delete(k) : n.add(k); return n; });

  return (
    <div className="set-block">
      <div className="row set-row-mb">
        <strong>{t("Restos de trabajos")}</strong><span className="spacer" />
        <button type="button" className="ghost" disabled={busy} onClick={scan}>{busy && !items ? t("Buscando…") : "Buscar restos"}</button>
      </div>
      <p className="hint set-flush">
        {t("Carpetas de medios y temporales que ya no pertenecen a ningún trabajo (por ejemplo tras borrar el historial). Los archivos pueden seguir sembrándose en qBittorrent: revisa la lista antes de borrar.")}
      </p>
      {items && items.length === 0 && <p className="muted small">{t("No hay restos.")}</p>}
      {items && items.length > 0 && (
        <>
          <div className="table-wrap"><table>
            <thead><tr><th><span className="sr-only">{t("Seleccionar")}</span></th><th>{t("Tipo")}</th><th>{t("Carpeta")}</th><th>{t("Tamaño")}</th><th>{t("Modificada")}</th></tr></thead>
            <tbody>{items.map((o) => (
              <tr key={leftoverKey(o)}>
                <td><input type="checkbox" checked={picked.has(leftoverKey(o))} onChange={() => toggle(o)} aria-label={`Seleccionar ${o.name}`} /></td>
                <td>{o.kind === "media" ? "Medios" : "Temporal"}</td><td className="small">{o.name}</td>
                <td>{fmtBytes(o.size)}</td><td className="small">{new Date(o.modified).toLocaleString()}</td>
              </tr>))}
            </tbody>
          </table></div>
          <div className="row set-row-flush">
            <button type="button" className="ghost danger" disabled={busy || picked.size === 0} onClick={remove}>{t("Borrar seleccionadas (")}{picked.size})</button>
          </div>
        </>
      )}
      {msg && <span className={msg.ok ? "ok small" : "error small"} role="status">{msg.text}</span>}
    </div>
  );
}

// ---- server log ---------------------------------------------------------------------------------------------------

export function ServerLog() {
  const [open, setOpen] = useState(false);
  const [level, setLevel] = useState("");
  const [text, setText] = useState("");
  const [query, setQuery] = useState("");
  const [lines, setLines] = useState<ServerLogLine[] | null>(null);
  const [auto, setAuto] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => { const entry = setTimeout(() => setQuery(text.trim()), 300); return () => clearTimeout(entry); }, [text]);

  const load = useCallback(() => {
    const params = new URLSearchParams({ limit: "200" });
    if (level) params.set("level", level);
    if (query) params.set("q", query);
    api<ServerLogLine[]>(`/logs?${params}`).then((r) => { setLines(r); setError(null); }).catch((e) => setError((e as Error).message));
  }, [level, query]);

  useEffect(() => {
    if (!open) return;
    load();
    if (!auto) return;
    const timer = setInterval(load, 5000);
    return () => clearInterval(timer);
  }, [open, auto, load]);

  return (
    <details onToggle={(e) => setOpen((e.currentTarget as HTMLDetailsElement).open)}>
      <summary>{t("Ver el registro (últimos mensajes del servidor)")}</summary>
      <p className="hint set-hint-y8">
        {t("Lo que el servidor ha ido anotando desde que arrancó (se guardan los últimos 2000 mensajes). Las claves, tokens y passkeys se ocultan antes de guardarse. Las métricas para Prometheus están en")} <code>/api/metrics</code> {t("(con el token de API de un administrador).")}
      </p>
      <div className="row">
        <select value={level} onChange={(e) => setLevel(e.target.value)} aria-label={t("Nivel")} className="set-w-auto">
          <option value="">{t("Todo")}</option><option value="warning">{t("Avisos y errores")}</option><option value="error">{t("Solo errores")}</option>
        </select>
        <input type="search" value={text} onChange={(e) => setText(e.target.value)} placeholder={t("Buscar en el registro")} aria-label={t("Buscar en el registro")} className="set-search" />
        <label className="inline small"><input type="checkbox" checked={auto} onChange={(e) => setAuto(e.target.checked)} /> {t("Actualizar solo")}</label>
        <span className="spacer" />
        <button type="button" className="ghost" onClick={() => void downloadFile("/logs/download", "autouploadrr.log")}>{t("Descargar")}</button>
      </div>
      {error && <p className="error">{error}</p>}
      {lines && lines.length === 0 && <p className="muted small">{t("Nada que mostrar con ese filtro.")}</p>}
      {lines && lines.length > 0 && (
        <div className="serverlog" role="log" aria-label={t("Registro del servidor")}>
          {lines.map((l) => (
            <div key={l.id} className={`slog slog-${l.level.toLowerCase()}`}>
              <time>{new Date(l.at).toLocaleTimeString("es")}</time>
              <span className="lvl">{l.level}</span>
              <span className="msg"><span className="muted">{l.logger}</span> {l.message}</span>
            </div>
          ))}
        </div>
      )}
    </details>
  );
}

// ---- secret key rotation -----------------------------------------------------------------------------------------

export function RotateKey() {
  const toast = useToast();
  const [open, setOpen] = useState(false);
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function rotate() {
    if (!confirm(t("¿Cambiar la clave secreta ahora?\n\nTodos los demás usuarios tendrán que volver a entrar, y las copias de seguridad hechas ANTES solo se podrán restaurar con la clave anterior, que no se conserva."))) return;
    setBusy(true); setError(null);
    try {
      const r = await api<{ rotated: { settings: number; two_factor: number } }>("/settings/rotate-key", { method: "POST", json: { password } });
      toast.ok(t("Clave cambiada: {settings} grupo(s) de ajustes y {two_factor} clave(s) de doble factor re-cifrados.", { settings: r.rotated.settings, two_factor: r.rotated.two_factor }));
      setOpen(false); setPassword("");
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  return (
    <div>
      <p className="hint set-hint-b8">
        {t("La clave secreta (")}<code>.secret_key</code> {t("en el volumen de datos) cifra las claves de trackers, TMDb, qBittorrent y Telegram y los secretos del doble factor, y firma los accesos. Cámbiala si crees que se ha filtrado. Todo se re-cifra de una vez (o no cambia nada) y tú sigues dentro. Si la pusiste en")} <code>AUR_SECRET_KEY</code> {t("no se puede cambiar desde aquí.")}
      </p>
      {!open ? (
        <button type="button" className="ghost" onClick={() => setOpen(true)}>{t("Cambiar la clave secreta…")}</button>
      ) : (
        <div className="row set-row-flush">
          <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} placeholder={t("Tu contraseña del panel")} autoComplete="current-password" aria-label={t("Tu contraseña")} className="set-w260" />
          <button type="button" className="danger" disabled={busy || !password} onClick={rotate}>{busy ? t("Cambiando…") : t("Cambiar la clave")}</button>
          <button type="button" className="ghost" disabled={busy} onClick={() => { setOpen(false); setPassword(""); setError(null); }}>{t("Cancelar")}</button>
        </div>
      )}
      {error && <p className="error set-error-mt">{error}</p>}
    </div>
  );
}

// ---- database backups --------------------------------------------------------------------------------------

export function Backups() {
  const [listing, setListing] = useState<BackupListing | null>(null);
  const items = listing?.items ?? null;
  const [busy, setBusy] = useState(false);
  const [restarting, setRestarting] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);

  const refresh = useCallback(() => {
    api<BackupListing>("/settings/backups").then(setListing).catch((e) => setMsg({ ok: false, text: (e as Error).message }));
  }, []);
  useEffect(refresh, [refresh]);

  async function run(action: () => Promise<string | void>) {
    setBusy(true); setMsg(null);
    try { const text = await action(); if (text) setMsg({ ok: true, text }); refresh(); }
    catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
    finally { setBusy(false); }
  }

  const create = () => run(async () => { const b = await api<Backup>("/settings/backups", { method: "POST" }); return `Copia creada: ${b.name}.`; });
  const stageRestore = (b: Backup) => confirm(
    t("¿Restaurar la copia {name}?\n\nSustituirá la base de datos actual (trabajos, usuarios y ajustes) cuando el servidor se reinicie. La actual se guardará como pre-restore-*.", { name: b.name }))
    ? run(async () => {
      const send = (passphrase?: string) => api(`/settings/backups/${b.name}/restore`, { method: "POST", json: passphrase ? { passphrase } : {} });
      try { await send(); }
      catch (e) {   // a sealed copy made with another passphrase than the saved one: ask for it
        if (!b.encrypted || !(e instanceof ApiError) || e.status !== 422 || !/contraseña|cifrada/i.test(e.message)) throw e;
        const typed = prompt(t("Contraseña con la que se cifró esta copia:"));
        if (!typed) return;
        await send(typed);
      }
      return t("Copia preparada. Se aplicará al reiniciar el servidor.");
    })
    : undefined;
  const cancelRestore = () => run(async () => { await api("/settings/restore", { method: "DELETE" }); return t("Restauración cancelada."); });

  async function restartNow() {
    setMsg(null);
    try {
      try { await api("/settings/restart", { method: "POST", json: { force: false } }); }
      catch (e) {
        if (!(e instanceof ApiError) || e.status !== 409) throw e;
        if (!confirm(t("{message}\n\n¿Reiniciar de todos modos?", { message: e.message }))) return;
        await api("/settings/restart", { method: "POST", json: { force: true } });
      }
      setRestarting(true);
      const started = Date.now();
      const poll = setInterval(async () => {          // wait for the server to go down and come back, then reload
        try { if ((await fetch("/api/health")).ok && Date.now() - started > 4000) { clearInterval(poll); location.reload(); } } catch { /* still down */ }
      }, 1500);
    } catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
  }

  const remove = (b: Backup) => confirm(t("¿Borrar la copia {name}?", { name: b.name })) ? run(async () => { await api(`/settings/backups/${b.name}`, { method: "DELETE" }); }) : undefined;

  return (
    <div>
      <div className="row set-row-mb">
        <strong>{t("Copias guardadas")}</strong><span className="spacer" />
        <button type="button" className="ghost" disabled={busy} onClick={create}>{t("Crear copia ahora")}</button>
      </div>
      <p className="hint set-flush">
        {t("Se guardan en")} <code>/data/backups</code>{t(". La copia")} <strong>{t("no incluye la clave de cifrado")}</strong> (<code>/data/.secret_key</code>){t("): guárdala aparte, sin ella las API keys de la copia no se pueden descifrar. Para restaurar: para el contenedor, sustituye")} <code>/data/app.db</code> {t("por la copia (y borra")} <code>app.db-wal</code> {t("y")} <code>app.db-shm</code>{t(") y arranca de nuevo.")}
      </p>
      {listing?.last_restore && (
        <p className={listing.last_restore.ok ? "ok small set-flush" : "error set-flush"} role="status">{listing.last_restore.message}</p>
      )}
      {listing?.pending && (
        <div className="notice warn" role="status">
          <span>{t("La copia")} <strong>{listing.pending}</strong> {t("sustituirá la base de datos")} <strong>{t("al reiniciar el servidor")}</strong>.</span>
          <button type="button" disabled={busy || restarting} onClick={restartNow}>{restarting ? t("Reiniciando…") : "Reiniciar ahora"}</button>
          <button type="button" className="ghost" disabled={busy || restarting} onClick={cancelRestore}>{t("Cancelar")}</button>
          <p className="hint set-flush">{t("Reiniciar apaga el servidor y Docker lo vuelve a arrancar (con")} <code>restart: unless-stopped</code>{t(", como trae el compose). Si lo prefieres, reinicia el contenedor tú.")}</p>
        </div>
      )}
      {items && items.length === 0 && <p className="muted small">{t("Todavía no hay copias.")}</p>}
      {items && items.length > 0 && (
        <div className="table-wrap"><table>
          <thead><tr><th>{t("Copia")}</th><th>{t("Fecha")}</th><th>{t("Tamaño")}</th><th><span className="sr-only">{t("Acciones")}</span></th></tr></thead>
          <tbody>{items.map((b) => (
            <tr key={b.name}>
              <td className="small">{b.name}{b.encrypted && <span className="tag ok" title={t("Cifrada con contraseña")}>{t("🔒 cifrada")}</span>}</td><td className="small">{new Date(b.created).toLocaleString()}</td><td>{fmtBytes(b.size)}</td>
              <td className="set-nowrap">
                <button type="button" className="ghost" disabled={busy} onClick={() => run(() => downloadFile(`/settings/backups/${b.name}`, b.name))}>{t("Descargar")}</button>{" "}
                <button type="button" className="ghost" disabled={busy || restarting} onClick={() => stageRestore(b)}>{t("Restaurar")}</button>{" "}
                <button type="button" className="ghost danger" disabled={busy} onClick={() => remove(b)}>{t("Borrar")}</button>
              </td>
            </tr>))}
          </tbody>
        </table></div>
      )}
      {msg && <span className={msg.ok ? "ok small" : "error small"} role="status">{msg.text}</span>}
    </div>
  );
}

// ---- diagnostics -------------------------------------------------------------------------------------------------

const DIAG_ICON: Record<DiagnosticItem["status"], string> = { ok: "✔", warn: "!", fail: "✘", skipped: "–" };

export function Diagnostics() {
  const [items, setItems] = useState<DiagnosticItem[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function run() {
    setBusy(true); setError(null);
    try { setItems((await api<{ items: DiagnosticItem[] }>("/settings/diagnostics", { method: "POST" })).items); }
    catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  const groups = items ? [...new Set(items.map((i) => i.group))] : [];
  const bad = items?.filter((i) => i.status === "fail").length ?? 0;
  const warn = items?.filter((i) => i.status === "warn").length ?? 0;

  return (
    <div>
      <p className="hint set-hint-b10">
        {t("Comprueba de una vez TMDb, los hosts de imágenes, qBittorrent, Telegram, los trackers, ffmpeg, MediaInfo y las carpetas. Solo lee: no sube imágenes, no manda mensajes ni añade nada a qBittorrent. Prueba con lo que está")} <strong>{t("guardado")}</strong>{t("; guarda antes los cambios pendientes.")}
      </p>
      <div className="row set-row-mb">
        <button type="button" disabled={busy} onClick={run}>{busy ? t("Comprobando…") : items ? "Volver a comprobar" : t("Ejecutar el diagnóstico")}</button>
        {items && !busy && (
          <span className={bad ? "error small" : warn ? "small" : "ok small"} role="status">
            {bad ? t("{n} problema(s)", { n: bad }) : warn ? t("Todo responde, con {warn} aviso(s)", { warn }) : t("Todo en orden")}
          </span>
        )}
      </div>
      {error && <p className="error">{error}</p>}
      {groups.map((group) => (
        <div key={group} className="diag-group">
          <h4>{group}</h4>
          <ul className="diag">
            {items!.filter((i) => i.group === group).map((i) => (
              <li key={i.id} className={`diag-${i.status}`}>
                <span className="diag-icon" aria-label={i.status}>{DIAG_ICON[i.status]}</span>
                <span className="diag-name">{i.name}</span>
                <span className="diag-msg">{i.message}</span>
                <span className="muted small">{i.ms} ms</span>
              </li>
            ))}
          </ul>
        </div>
      ))}
    </div>
  );
}

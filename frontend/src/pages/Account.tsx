import { useCallback, useEffect, useState, type FormEvent } from "react";
import { api, type ApiTokenInfo, type SessionInfo } from "../api";
import { useToast } from "../toast";
import { DEFAULT_PREFS, loadPrefs, savePrefs, type Prefs } from "../notifier";
import { useAuth } from "../auth";
import { ErrorNote } from "../components";
import { keyToBytes, pushState, pushSupported, subscriptionBody } from "../push";
import { t } from "../i18n";
import "../styles/account.css";

export default function Account() {
  const { user } = useAuth();
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [again, setAgain] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setDone(false);
    if (next !== again) {
      setError(t("Las dos contraseñas nuevas no coinciden."));
      return;
    }
    setBusy(true);
    try {
      await api<{ token: string }>("/auth/password", {
        method: "POST",
        json: { current_password: current, new_password: next },
      });
      // the server replaced the session cookie: the old one stopped working with the old password
      setCurrent(""); setNext(""); setAgain("");
      setDone(true);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <h2>{t("Cuenta")}</h2>
      <p className="muted">{t("Sesión iniciada como")} <strong>{user?.email}</strong> ({user?.role === "admin" ? "administrador" : "usuario"}).</p>
      <form className="card form acc-card-sm" onSubmit={submit}>
        <h3 className="acc-title">{t("Cambiar contraseña")}</h3>
        <label>{t("Contraseña actual")}
          <input type="password" value={current} onChange={(e) => setCurrent(e.target.value)} required autoComplete="current-password" />
        </label>
        <label>{t("Contraseña nueva (mínimo 10 caracteres)")}
          <input type="password" value={next} onChange={(e) => setNext(e.target.value)} required minLength={10} maxLength={128} autoComplete="new-password" />
        </label>
        <label>{t("Repite la contraseña nueva")}
          <input type="password" value={again} onChange={(e) => setAgain(e.target.value)} required minLength={10} maxLength={128} autoComplete="new-password" />
        </label>
        <p className="hint">{t("Al cambiarla se cierran tus otras sesiones abiertas; esta sigue activa.")}</p>
        <ErrorNote error={error} />
        {done && <p className="ok acc-flush" role="status">{t("Contraseña cambiada.")}</p>}
        <button disabled={busy}>{busy ? t("Guardando…") : t("Cambiar contraseña")}</button>
      </form>
      <Sessions />
      <BrowserAlerts />
      <PushAlerts />
      <TwoFactor />
      <Tokens />
    </>
  );
}

function Tokens() {
  const [items, setItems] = useState<ApiTokenInfo[] | null>(null);
  const [name, setName] = useState("");
  const [fresh, setFresh] = useState<string | null>(null);      // the secret, shown once, never stored by the page
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    api<ApiTokenInfo[]>("/tokens").then(setItems).catch((e) => setError((e as Error).message));
  }, []);
  useEffect(load, [load]);

  async function create(e: FormEvent) {
    e.preventDefault();
    setError(null); setCopied(false);
    try {
      const made = await api<ApiTokenInfo & { token: string }>("/tokens", { method: "POST", json: { name: name.trim() } });
      setFresh(made.token); setName(""); load();
    } catch (err) { setError((err as Error).message); }
  }

  async function revoke(entry: ApiTokenInfo) {
    if (!confirm(t("¿Revocar el token «{name}»? Lo que lo use dejará de funcionar.", { name: entry.name }))) return;
    try { await api(`/tokens/${entry.id}`, { method: "DELETE" }); load(); } catch (err) { setError((err as Error).message); }
  }

  async function copy() {
    if (!fresh) return;
    try { await navigator.clipboard.writeText(fresh); setCopied(true); } catch { setError(t("No se pudo copiar: selecciónalo a mano.")); }
  }

  return (
    <section className="card form acc-card">
      <h3 className="acc-title">{t("Tokens de API")}</h3>
      <p className="hint">
        {t("Para que autobrr o un script creen trabajos sin iniciar sesión (o para que Prometheus lea las métricas). Un token actúa como tú, pero solo puede crear y consultar trabajos (nunca aprobar subidas ni tocar ajustes).")}{" "}
        <a href="/api/docs" target="_blank" rel="noreferrer noopener">{t("Documentación de la API (Swagger)")}</a>
      </p>
      <form className="row acc-flush-b" onSubmit={create}>
        <input value={name} onChange={(e) => setName(e.target.value)} placeholder={t("Nombre, p. ej. Sonarr")} maxLength={60} required aria-label={t("Nombre del token")} />
        <button>{t("Crear token")}</button>
      </form>
      <ErrorNote error={error} />
      {fresh && (
        <div className="notice" role="status">
          <p className="acc-flush">{t("Cópialo ahora:")} <strong>{t("no se vuelve a mostrar")}</strong>.</p>
          <p className="acc-fresh-line"><code className="acc-break">{fresh}</code></p>
          <button type="button" className="ghost" onClick={copy}>{copied ? "Copiado" : "Copiar"}</button>{" "}
          <button type="button" className="ghost" onClick={() => setFresh(null)}>{t("Ya lo he guardado")}</button>
          <details><summary className="small">{t("Ejemplo")}</summary>
            <pre className="small acc-wrap">{`curl -X POST ${window.location.origin}/api/jobs \\\n  -H "Authorization: Bearer ${fresh}" -H "Content-Type: application/json" \\\n  -d '{"source":"/media/mi-pelicula.mkv","trackers":["TRACKER"],"review":true}'`}</pre>
          </details>
        </div>
      )}
      {items && items.length === 0 && <p className="muted small acc-flush">{t("Todavía no tienes tokens.")}</p>}
      {items && items.length > 0 && (
        <div className="table-wrap"><table>
          <thead><tr><th>{t("Nombre")}</th><th>{t("Empieza por")}</th><th>{t("Creado")}</th><th>{t("Último uso")}</th><th><span className="sr-only">{t("Acciones")}</span></th></tr></thead>
          <tbody>{items.map((entry) => (
            <tr key={entry.id}>
              <td>{entry.name}</td><td><code>{entry.prefix}…</code></td>
              <td className="small">{new Date(entry.created_at).toLocaleDateString()}</td>
              <td className="small">{entry.last_used_at ? new Date(entry.last_used_at).toLocaleString() : "nunca"}</td>
              <td><button type="button" className="ghost danger" onClick={() => revoke(entry)}>{t("Revocar")}</button></td>
            </tr>))}
          </tbody>
        </table></div>
      )}
    </section>
  );
}

function TwoFactor() {
  const [state, setState] = useState<{ enabled: boolean; recovery_left: number } | null>(null);
  const [setup, setSetup] = useState<{ secret: string; uri: string; qr: string } | null>(null);
  const [code, setCode] = useState("");
  const [recovery, setRecovery] = useState<string[] | null>(null);    // shown once, never kept
  const [off, setOff] = useState({ open: false, password: "", code: "" });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => {
    api<{ enabled: boolean; recovery_left: number }>("/auth/2fa").then(setState).catch((e) => setError((e as Error).message));
  }, []);
  useEffect(load, [load]);

  async function run(fn: () => Promise<void>) {
    setBusy(true); setError(null);
    try { await fn(); } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }

  const start = () => run(async () => setSetup(await api<{ secret: string; uri: string; qr: string }>("/auth/2fa/setup", { method: "POST" })));
  const confirm_ = (e: FormEvent) => { e.preventDefault(); return run(async () => {
    const r = await api<{ recovery_codes: string[] }>("/auth/2fa/enable", { method: "POST", json: { code: code.trim() } });
    setRecovery(r.recovery_codes); setSetup(null); setCode(""); load();
  }); };
  const disable = (e: FormEvent) => { e.preventDefault(); return run(async () => {
    await api("/auth/2fa/disable", { method: "POST", json: { password: off.password, code: off.code.trim() } });
    setOff({ open: false, password: "", code: "" }); setRecovery(null); load();
  }); };

  return (
    <section className="card form acc-card">
      <h3 className="acc-title">{t("Doble factor (TOTP)")}</h3>
      <p className="hint">
        {t("Además de la contraseña, el acceso pide un código de 6 dígitos de una app como Aegis, Google Authenticator, 1Password o Authy. Los tokens de API no lo usan (son otra credencial).")}
      </p>
      <ErrorNote error={error} />
      {state && !state.enabled && !setup && <button type="button" disabled={busy} onClick={start}>{t("Activar el doble factor")}</button>}
      {setup && (
        <form onSubmit={confirm_} className="form">
          <p className="acc-flush">{t("1. En tu app de autenticación elige")} <strong>{t("escanear un código QR")}</strong>:</p>
          <img className="qr" src={setup.qr} alt={t("Código QR para añadir la cuenta a tu app de autenticación")} width={198} height={198} />
          <p className="hint">{t("¿No puedes escanearlo? Añade la cuenta")} <strong>{t("a mano")}</strong> {t("(tipo «basado en tiempo») con esta clave:")}</p>
          <p className="acc-flush"><code className="acc-secret">{setup.secret}</code></p>
          <p className="hint">{t("Si estás en el móvil:")} <a href={setup.uri}>{t("abrir en la app")}</a>.</p>
          <label>{t("2. Escribe el código que muestra la app")}
            <input value={code} onChange={(e) => setCode(e.target.value)} required inputMode="numeric" autoComplete="one-time-code" maxLength={8} placeholder="123456" className="acc-code-input" />
          </label>
          <div className="row acc-flush-b">
            <button disabled={busy}>{t("Confirmar y activar")}</button>
            <button type="button" className="ghost" onClick={() => { setSetup(null); setCode(""); }}>{t("Cancelar")}</button>
          </div>
        </form>
      )}
      {recovery && (
        <div className="notice" role="status">
          <p className="acc-flush"><strong>{t("Guarda estos códigos de recuperación.")}</strong> {t("Cada uno sirve una vez si pierdes el móvil y")} <strong>{t("no se vuelven a mostrar")}</strong>.</p>
          <pre className="acc-codes">{recovery.join("\n")}</pre>
          <button type="button" className="ghost" onClick={() => setRecovery(null)}>{t("Ya los he guardado")}</button>
        </div>
      )}
      {state?.enabled && (
        <>
          <p className="ok acc-flush">{t("Activado. Códigos de recuperación sin usar:")} {state.recovery_left}.</p>
          {!off.open ? (
            <button type="button" className="ghost danger" onClick={() => setOff({ ...off, open: true })}>{t("Desactivar…")}</button>
          ) : (
            <form onSubmit={disable} className="form">
              <label>{t("Contraseña")}<input type="password" value={off.password} onChange={(e) => setOff({ ...off, password: e.target.value })} required autoComplete="current-password" /></label>
              <label>{t("Código de la app (o de recuperación)")}
                <input value={off.code} onChange={(e) => setOff({ ...off, code: e.target.value })} required autoComplete="one-time-code" maxLength={32} />
              </label>
              <div className="row acc-flush-b">
                <button disabled={busy}>{t("Desactivar el doble factor")}</button>
                <button type="button" className="ghost" onClick={() => setOff({ open: false, password: "", code: "" })}>{t("Cancelar")}</button>
              </div>
            </form>
          )}
        </>
      )}
    </section>
  );
}

function BrowserAlerts() {
  const supported = typeof Notification !== "undefined";
  const [prefs, setPrefs] = useState<Prefs>(() => loadPrefs());
  const [permission, setPermission] = useState<string>(supported ? Notification.permission : "denied");
  const [msg, setMsg] = useState<string | null>(null);

  const update = (next: Prefs) => { setPrefs(next); savePrefs(next); };

  async function enable() {
    setMsg(null);
    const result = permission === "granted" ? "granted" : await Notification.requestPermission();
    setPermission(result);
    if (result === "granted") update({ ...prefs, enabled: true });
    else setMsg(t("El navegador no ha dado permiso. Puedes cambiarlo en los ajustes del sitio (el candado junto a la dirección)."));
  }

  function test() {
    try { new Notification("AutoUploadrr", { body: t("Así se verán los avisos.") }); setMsg(null); }
    catch { setMsg(t("No se pudo mostrar el aviso de prueba.")); }
  }

  return (
    <section className="card form acc-card">
      <h3 className="acc-title">{t("Avisos del navegador")}</h3>
      <p className="hint">
        {t("Un aviso de escritorio cuando un trabajo llega a revisión, se completa o falla,")} <strong>{t("mientras el panel está abierto")}</strong> {t("en alguna pestaña y no la estás mirando. Es una preferencia de este navegador. Con el panel cerrado usa los avisos push de más abajo, o los de Telegram. El título de la pestaña siempre muestra cuántos trabajos esperan revisión, p. ej. «(2) AutoUploadrr».")}
      </p>
      {!supported && <p className="error">{t("Este navegador no admite avisos.")}</p>}
      {supported && !window.isSecureContext && <p className="error">{t("El navegador solo permite avisos en HTTPS o en localhost.")}</p>}
      {supported && window.isSecureContext && (
        <>
          {permission === "denied" && <p className="error">{t("Los avisos están bloqueados para este sitio en el navegador.")}</p>}
          {!(prefs.enabled && permission === "granted") ? (
            <button type="button" disabled={permission === "denied"} onClick={enable}>{t("Activar los avisos")}</button>
          ) : (
            <>
              <fieldset>
                <legend>{t("Avisar cuando…")}</legend>
                <label className="inline"><input type="checkbox" checked={prefs.review} onChange={(e) => update({ ...prefs, review: e.target.checked })} /> {t("un trabajo esté listo para revisar")}</label>
                <label className="inline"><input type="checkbox" checked={prefs.failed} onChange={(e) => update({ ...prefs, failed: e.target.checked })} /> {t("un trabajo falle")}</label>
                <label className="inline"><input type="checkbox" checked={prefs.done} onChange={(e) => update({ ...prefs, done: e.target.checked })} /> {t("una subida se complete")}</label>
              </fieldset>
              <div className="row acc-flush-b">
                <button type="button" className="ghost" onClick={test}>{t("Probar")}</button>
                <button type="button" className="ghost" onClick={() => update({ ...DEFAULT_PREFS, enabled: false })}>{t("Desactivar")}</button>
              </div>
            </>
          )}
        </>
      )}
      {msg && <p className="error" role="status">{msg}</p>}
    </section>
  );
}

function PushAlerts() {
  const toast = useToast();
  const supported = pushSupported() && window.isSecureContext;
  const [subscribed, setSubscribed] = useState(false);
  const [permission, setPermission] = useState<string>(supported ? Notification.permission : "denied");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const registration = () => navigator.serviceWorker.getRegistration("/");
  useEffect(() => {
    if (!supported) return;
    registration().then((reg) => reg?.pushManager.getSubscription()).then((sub) => setSubscribed(Boolean(sub))).catch(() => setSubscribed(false));
  }, [supported]);

  async function enable() {
    setBusy(true);
    setError(null);
    try {
      const result = await Notification.requestPermission();
      setPermission(result);
      if (result !== "granted") { setError(t("El navegador no ha dado permiso. Puedes cambiarlo en los ajustes del sitio (el candado junto a la dirección).")); return; }
      await navigator.serviceWorker.register("/sw.js");
      const reg = await navigator.serviceWorker.ready;
      const { key } = await api<{ key: string }>("/push/key");
      const sub = (await reg.pushManager.getSubscription()) ?? (await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: keyToBytes(key) as BufferSource }));
      await api("/push/subscribe", { method: "POST", json: subscriptionBody(sub) });
      setSubscribed(true);
      toast.ok(t("Avisos push activados en este dispositivo."));
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function disable() {
    setBusy(true);
    setError(null);
    try {
      const sub = await (await registration())?.pushManager.getSubscription();
      if (sub) {
        await api("/push/unsubscribe", { method: "POST", json: { endpoint: sub.endpoint } });
        await sub.unsubscribe();
      }
      setSubscribed(false);
      toast.ok(t("Avisos push desactivados en este dispositivo."));
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function test() {
    setBusy(true);
    setError(null);
    try {
      const r = await api<{ sent: number; failed: number }>("/push/test", { method: "POST" });
      if (r.sent > 0) toast.ok(`Aviso enviado a ${r.sent} dispositivo(s).`);
      else setError(t("El servicio de notificaciones del navegador no aceptó el aviso. Inténtalo otra vez o vuelve a activar los avisos."));
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  const state = pushState(supported, permission, subscribed);
  return (
    <section className="card form acc-card">
      <h3 className="acc-title">{t("Avisos push (con el panel cerrado)")}</h3>
      <p className="hint">
        {t("El navegador te avisa cuando un trabajo tuyo llega a revisión, se completa o falla,")} <strong>{t("aunque no tengas el panel abierto")}</strong>{t(". Si eres administrador, también de los de los demás. Hay que activarlo en cada dispositivo. Las notificaciones viajan cifradas por el servicio de tu navegador (Google, Mozilla, Microsoft o Apple); solo llevan el título del trabajo. Necesita HTTPS o localhost.")}
      </p>
      {state === "unsupported" && <p className="error">{t("Este navegador no admite avisos push, o la página no está en HTTPS ni en localhost.")}</p>}
      {state === "blocked" && <p className="error">{t("Los avisos están bloqueados para este sitio en el navegador.")}</p>}
      {(state === "off") && <button type="button" disabled={busy} onClick={enable}>{busy ? t("Activando…") : t("Activar en este dispositivo")}</button>}
      {state === "on" && (
        <div className="row acc-flush-b">
          <span className="ok">{t("Activados en este dispositivo.")}</span>
          <span className="spacer" />
          <button type="button" className="ghost" disabled={busy} onClick={test}>{t("Enviar una prueba")}</button>
          <button type="button" className="ghost" disabled={busy} onClick={disable}>{t("Desactivar")}</button>
        </div>
      )}
      <ErrorNote error={error} />
    </section>
  );
}

function Sessions() {
  const toast = useToast();
  const [items, setItems] = useState<SessionInfo[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    api<SessionInfo[]>("/sessions").then(setItems).catch((e) => setError((e as Error).message));
  }, []);
  useEffect(load, [load]);

  async function end(s: SessionInfo) {
    if (!confirm(s.current ? t("¿Cerrar ESTA sesión? Tendrás que volver a entrar.") : t("¿Cerrar la sesión de {device} ({ip})?", { device: s.device, ip: s.ip }))) return;
    try {
      await api(`/sessions/${s.id}`, { method: "DELETE" });
      if (s.current) { location.reload(); return; }
      toast.ok(t("Sesión cerrada."));
      load();
    } catch (e) { setError((e as Error).message); }
  }

  async function endOthers() {
    if (!confirm(t("¿Cerrar todas las demás sesiones? Esta seguirá abierta."))) return;
    try {
      const r = await api<{ ended: number }>("/sessions/others", { method: "DELETE" });
      toast.ok(r.ended ? t("{ended} sesión(es) cerrada(s).", { ended: r.ended }) : t("No había otras sesiones."));
      load();
    } catch (e) { setError((e as Error).message); }
  }

  return (
    <section className="card form acc-card">
      <h3 className="acc-title">{t("Sesiones abiertas")}</h3>
      <p className="hint">
        {t("Dónde has entrado con tu cuenta. Si ves una que no reconoces, ciérrala y cambia tu contraseña. Cerrar una sesión surte efecto al instante.")}
      </p>
      <ErrorNote error={error} />
      {items && (
        <div className="table-wrap"><table>
          <thead><tr><th>{t("Dispositivo")}</th><th>{t("Dirección IP")}</th><th>{t("Entró")}</th><th>{t("Última actividad")}</th><th><span className="sr-only">{t("Acciones")}</span></th></tr></thead>
          <tbody>{items.map((s) => (
            <tr key={s.id}>
              <td>{s.device}{s.current && <span className="tag ok">{t("esta sesión")}</span>}</td>
              <td className="small">{s.ip || "—"}</td>
              <td className="small">{new Date(s.created_at).toLocaleString()}</td>
              <td className="small">{new Date(s.last_seen_at).toLocaleString()}</td>
              <td><button type="button" className="ghost danger" onClick={() => end(s)}>{t("Cerrar")}</button></td>
            </tr>))}
          </tbody>
        </table></div>
      )}
      {items && items.length > 1 && <button type="button" className="ghost" onClick={endOthers}>{t("Cerrar todas las demás")}</button>}
    </section>
  );
}

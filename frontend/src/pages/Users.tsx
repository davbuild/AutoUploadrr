import { useCallback, useEffect, useState, type FormEvent } from "react";
import { api, type User } from "../api";
import { useAuth } from "../auth";
import { ErrorNote } from "../components";
import { useToast } from "../toast";
import { t } from "../i18n";

export default function Users() {
  const { user: me } = useAuth();
  const [users, setUsers] = useState<User[]>([]);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [role, setRole] = useState("user");
  const [resetting, setResetting] = useState<number | null>(null);
  const [resetPw, setResetPw] = useState("");
  const [error, setError] = useState<string | null>(null);
  const toast = useToast();

  const load = useCallback(() => {
    api<User[]>("/users").then(setUsers).catch((e) => setError((e as Error).message));
  }, []);
  useEffect(load, [load]);

  async function add(e: FormEvent) {
    e.preventDefault();
    setError(null);
    try {
      await api("/users", { method: "POST", json: { email, password, role } });
      setEmail("");
      setPassword("");
      load();
    } catch (err) {
      setError((err as Error).message);
    }
  }

  async function remove(u: User) {
    if (!confirm(t("¿Eliminar a {email}?", { email: u.email }))) return;
    try {
      await api(`/users/${u.id}`, { method: "DELETE" });
      load();
    } catch (err) {
      setError((err as Error).message);
    }
  }

  async function endSessions(u: User) {
    if (!confirm(t("¿Cerrar todas las sesiones de {email}?", { email: u.email }) + (u.id === me?.id ? " " + t("La tuya actual se mantiene.") : ""))) return;
    try {
      const r = await api<{ ended: number }>(`/users/${u.id}/sessions`, { method: "DELETE" });
      toast.ok(t("{ended} sesión(es) de {email} cerrada(s).", { ended: r.ended, email: u.email }));
    } catch (err) {
      setError((err as Error).message);
    }
  }

  async function removeTwoFactor(u: User) {
    if (!confirm(t("¿Quitar el doble factor de {email}? Podrá volver a activarlo desde su cuenta.", { email: u.email }))) return;
    try {
      await api(`/users/${u.id}/2fa`, { method: "DELETE" });
      toast.ok(t("Doble factor de {email} quitado.", { email: u.email }));
      load();
    } catch (err) {
      setError((err as Error).message);
    }
  }

  async function reset(e: FormEvent, u: User) {
    e.preventDefault();
    setError(null);
    try {
      await api(`/users/${u.id}/password`, { method: "PUT", json: { new_password: resetPw } });
      toast.ok(t("Contraseña de {email} restablecida. Sus sesiones abiertas se han cerrado.", { email: u.email }));
      setResetting(null);
      setResetPw("");
    } catch (err) {
      setError((err as Error).message);
    }
  }

  return (
    <>
      <h2>{t("Usuarios")}</h2>
      <ErrorNote error={error} />
      <div className="card table-wrap">
        <table>
          <thead><tr><th>{t("Correo")}</th><th>{t("Rol")}</th><th>2FA</th><th><span className="sr-only">{t("Acciones")}</span></th></tr></thead>
          <tbody>
            {users.map((u) => (
              <tr key={u.id}>
                <td>{u.email}</td>
                <td>{u.role}</td>
                <td>{u.two_factor ? <span className="tag ok">{t("activo")}</span> : <span className="muted small">—</span>}</td>
                <td>
                  {resetting === u.id ? (
                    <form className="tmdbrow" onSubmit={(e) => reset(e, u)}>
                      <input type="password" value={resetPw} onChange={(e) => setResetPw(e.target.value)} required minLength={10}
                             maxLength={128} placeholder={t("Nueva contraseña (mín. 10)")} autoComplete="new-password" aria-label={t("Nueva contraseña de {email}", { email: u.email })} />
                      <button>{t("Guardar")}</button>
                      <button type="button" className="ghost" onClick={() => { setResetting(null); setResetPw(""); }}>{t("Cancelar")}</button>
                    </form>
                  ) : (
                    <>
                      {u.id !== me?.id && <button className="ghost" onClick={() => setResetting(u.id)}>{t("Restablecer contraseña")}</button>}{" "}
                      {u.two_factor && u.id !== me?.id && <button className="ghost" onClick={() => removeTwoFactor(u)}>{t("Quitar 2FA")}</button>}{" "}
                      <button className="ghost" onClick={() => endSessions(u)} title={t("Cierra todas sus sesiones abiertas")}>{t("Cerrar sesiones")}</button>{" "}
                      {u.id !== me?.id && <button className="ghost danger" onClick={() => remove(u)}>{t("Eliminar")}</button>}
                    </>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <h3>{t("Añadir usuario")}</h3>
      <form className="card form" onSubmit={add}>
        <label>{t("Correo")}<input type="email" value={email} onChange={(e) => setEmail(e.target.value)} required /></label>
        <label>{t("Contraseña (mín. 10 caracteres)")}
          <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} required minLength={10} autoComplete="new-password" />
        </label>
        <label>{t("Rol")}
          <select value={role} onChange={(e) => setRole(e.target.value)}>
            <option value="user">{t("Usuario")}</option>
            <option value="admin">{t("Administrador")}</option>
          </select>
        </label>
        <button>{t("Crear")}</button>
      </form>
    </>
  );
}

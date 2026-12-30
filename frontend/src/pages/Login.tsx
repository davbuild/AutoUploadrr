import { useState, type FormEvent } from "react";
import { useAuth } from "../auth";
import { t } from "../i18n";
import { ErrorNote } from "../components";

export default function Login() {
  const { login } = useAuth();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [code, setCode] = useState("");
  const [needCode, setNeedCode] = useState(false);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      if ((await login(email, password, needCode ? code.trim() : undefined)) === "code") {
        setNeedCode(true);
        setCode("");
      }
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="center">
      <form className="card login" onSubmit={submit}>
        <h1>AutoUploadrr</h1>
        <label>{t("Correo")}
          <input type="email" value={email} onChange={(e) => setEmail(e.target.value)} required autoFocus={!needCode} readOnly={needCode} autoComplete="username" />
        </label>
        <label>{t("Contraseña")}
          <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} required readOnly={needCode} autoComplete="current-password" />
        </label>
        {needCode && (
          <label>{t("Código de verificación")}
            <input value={code} onChange={(e) => setCode(e.target.value)} required autoFocus inputMode="numeric" autoComplete="one-time-code"
                   maxLength={32} placeholder="123456" spellCheck={false} />
            <span className="hint">{t("El de tu app de autenticación, o un código de recuperación.")}</span>
          </label>
        )}
        <ErrorNote error={error} />
        <button disabled={busy}>{busy ? t("Entrando…") : needCode ? t("Verificar") : t("Entrar")}</button>
      </form>
    </div>
  );
}

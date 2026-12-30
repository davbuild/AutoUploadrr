import { useEffect, useRef, useState } from "react";
import { NavLink, useLocation } from "react-router-dom";
import { chooseTheme, currentTheme } from "./theme";
import { setLang, t, useLang } from "./i18n";

/** Everything about "me" in one popover: account, language, theme and sign out. Closes on Escape, on a click outside and when the page changes. */
export function UserMenu({ email, onLogout }: { email: string; onLogout: () => void }) {
  const [open, setOpen] = useState(false);
  const [theme, setTheme] = useState(currentTheme);
  const lang = useLang();
  const box = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const { pathname } = useLocation();

  useEffect(() => setOpen(false), [pathname]);
  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => { if (!box.current?.contains(e.target as Node)) setOpen(false); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") { setOpen(false); trigger.current?.focus(); } };
    document.addEventListener("mousedown", away);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("mousedown", away); document.removeEventListener("keydown", esc); };
  }, [open]);

  const flip = () => { const next = theme === "dark" ? "light" : "dark"; chooseTheme(next); setTheme(next); };

  return (
    <div className="usermenu" ref={box}>
      <button ref={trigger} type="button" className="account" aria-haspopup="true" aria-expanded={open} onClick={() => setOpen(!open)} title={t("Tu cuenta")}>
        <span className="account-mail">{email}</span> <span aria-hidden="true">▾</span>
      </button>
      {open && (
        <div className="menu-pop" role="group" aria-label={t("Tu cuenta")}>
          <p className="menu-who small muted">{email}</p>
          <NavLink to="/account" className="menu-item">{t("Tu cuenta")}</NavLink>
          <div className="menu-row">
            <span>{t("Idioma")}</span>
            <span className="seg" role="group" aria-label={t("Idioma")}>
              {(["es", "en"] as const).map((l) => (
                <button key={l} type="button" aria-pressed={lang === l} onClick={() => setLang(l)}>{l.toUpperCase()}</button>
              ))}
            </span>
          </div>
          <button type="button" className="menu-item" onClick={flip}>
            {theme === "dark" ? "☀ " + t("Tema claro") : "☾ " + t("Tema oscuro")}
          </button>
          <hr />
          <button type="button" className="menu-item" onClick={onLogout}>{t("Salir")}</button>
        </div>
      )}
    </div>
  );
}

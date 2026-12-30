import { NavLink, Navigate, Route, Routes, useLocation } from "react-router-dom";
import { useEffect, useRef, useState, type RefObject } from "react";
import { api } from "./api";
import { useAuth } from "./auth";
import { t, useLang } from "./i18n";
import { UserMenu } from "./UserMenu";
import { showPage } from "./pageTitle";
import Login from "./pages/Login";
import Dashboard from "./pages/Dashboard";
import NewJob from "./pages/NewJob";
import JobDetail from "./pages/JobDetail";
import Settings from "./pages/Settings";
import Users from "./pages/Users";
import Account from "./pages/Account";
import Audit from "./pages/Audit";
import Health from "./pages/Health";
import Search from "./pages/Search";
import Trackers from "./pages/Trackers";
import BrowserNotifier from "./BrowserNotifier";

export default function App() {
  const { user, loading, logout } = useAuth();
  useLang();
  const main = useRef<HTMLElement>(null);
  if (loading) return <p className="center muted" role="status">{t("Cargando…")}</p>;
  if (!user) return <Login />;
  const admin = user.role === "admin";

  return (
    <div className="shell">
      <a className="skip" href="#main" onClick={(e) => { e.preventDefault(); main.current?.focus(); }}>{t("Saltar al contenido")}</a>
      <header className="topbar">
        <h1 className="brand">AutoUploadrr</h1>
        <nav aria-label={t("Principal")}>
          <NavLink to="/" end>{t("Panel")}</NavLink>
          <NavLink to="/jobs/new">{t("Nuevo job")}</NavLink>
          <NavLink to="/search">{t("Buscar")}</NavLink>
          <NavLink to="/trackers">{t("Trackers")}</NavLink>
          <NavLink to="/health">{t("Salud")}</NavLink>
          {admin && <span className="navsep" role="separator" aria-hidden="true" />}
          {admin && <NavLink to="/settings">{t("Ajustes")}</NavLink>}
          {admin && <NavLink to="/users">{t("Usuarios")}</NavLink>}
          {admin && <NavLink to="/audit">{t("Auditoría")}</NavLink>}
        </nav>
        <span className="spacer" />
        <UserMenu email={user.email} onLogout={logout} />
      </header>
      <main id="main" ref={main} tabIndex={-1}>
        <RouteAnnouncer main={main} />
        <BrowserNotifier />
        <Routes>
          <Route path="/" element={<Dashboard />} />
          <Route path="/jobs/new" element={<NewJob />} />
          <Route path="/search" element={<Search />} />
          <Route path="/trackers" element={<Trackers />} />
          <Route path="/health" element={<Health />} />
          <Route path="/jobs/:id" element={<><Dashboard /><JobDetail /></>} />
          <Route path="/settings" element={admin ? <Settings /> : <Navigate to="/" />} />
          <Route path="/users" element={admin ? <Users /> : <Navigate to="/" />} />
          <Route path="/audit" element={admin ? <Audit /> : <Navigate to="/" />} />
          <Route path="/account" element={<Account />} />
          <Route path="*" element={<Navigate to="/" />} />
        </Routes>
      </main>
      <Footer />
    </div>
  );
}

/** Which build this is, small, at the bottom: what to quote when reporting a problem. */
function Footer() {
  const [build, setBuild] = useState<{ version: string; commit: string } | null>(null);
  useEffect(() => { api<{ version: string; commit: string }>("/version").then(setBuild).catch(() => setBuild(null)); }, []);
  if (!build) return null;
  return (
    <footer className="appfooter">
      AutoUploadrr {build.version === "dev" ? t("(compilación local)") : `v${build.version}`}{build.commit && <> · <code>{build.commit.slice(0, 7)}</code></>}
      {" · © 2026 "}<a href="https://github.com/davbuild" target="_blank" rel="noreferrer">davbuild</a>{" · GPL-3.0"}
    </footer>
  );
}

/** After moving to another page: put the window title right and move focus to the content, so a screen reader announces the new page and the
 *  keyboard starts at its top instead of in the menu. The first load keeps the browser's own focus. */
function RouteAnnouncer({ main }: { main: RefObject<HTMLElement> }) {
  const { pathname } = useLocation();
  useLang();
  const first = useRef(true);
  useEffect(() => {
    showPage(pathname);
    if (first.current) { first.current = false; return; }
    main.current?.focus({ preventScroll: true });
  }, [pathname, main]);
  return null;
}

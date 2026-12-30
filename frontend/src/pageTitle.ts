import { t } from "./i18n";
import { titleWithBadge } from "./notifier";

/** The window title for a path: the page name first, so tabs and history entries tell pages apart. */
export function pageTitle(pathname: string): string {
  const name =
    pathname === "/" ? t("Panel")
    : pathname === "/jobs/new" ? t("Nuevo job")
    : pathname.startsWith("/jobs/") ? t("Trabajo")
    : pathname === "/search" ? t("Buscar")
    : pathname === "/health" ? t("Salud")
    : pathname === "/settings" ? t("Ajustes")
    : pathname === "/users" ? t("Usuarios")
    : pathname === "/audit" ? t("Auditoría")
    : pathname === "/account" ? t("Tu cuenta")
    : "";
  return name ? `${name} · AutoUploadrr` : "AutoUploadrr";
}

// The tab title is the page name plus, when jobs wait for a review, a counter in front. Two parts of the panel write it, so both go through here.
let base = "AutoUploadrr";
let pending = 0;

function apply(): void {
  if (typeof document !== "undefined") document.title = titleWithBadge(base, pending);
}

export function showPage(pathname: string): void { base = pageTitle(pathname); apply(); }
export function showPending(n: number): void { pending = n; apply(); }

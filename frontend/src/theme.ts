export type Theme = "light" | "dark";

const KEY = "aur.theme";

function stored(): Theme | null {
  try {
    const v = localStorage.getItem(KEY);
    return v === "light" || v === "dark" ? v : null;
  } catch { return null; }
}

/** The theme in force: the user's choice, else what the system prefers. */
export function currentTheme(): Theme {
  return stored() ?? (typeof matchMedia !== "undefined" && matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark");
}

export function applyTheme(theme: Theme = currentTheme()): void {
  document.documentElement.dataset.theme = theme;
}

export function chooseTheme(theme: Theme): void {
  try { localStorage.setItem(KEY, theme); } catch { /* storage blocked: it lasts until reload */ }
  applyTheme(theme);
}

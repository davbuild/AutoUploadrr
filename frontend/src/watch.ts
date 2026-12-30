export interface Provider { id: number | null; name: string; logo_url: string | null; search_url: string | null }
export type WatchGroup = "flatrate" | "free" | "ads" | "rent" | "buy";
export interface Watch { country: string; poster_url?: string | null; link: string | null; available: boolean; groups: Partial<Record<WatchGroup, Provider[]>> }

/** The order the groups are shown in: what is included in a subscription first, then free, then pay-per-title. */
const GROUP_ORDER: WatchGroup[] = ["flatrate", "free", "ads", "rent", "buy"];

export const GROUP_LABELS: Record<WatchGroup, string> = {
  flatrate: "Con suscripción", free: "Gratis", ads: "Gratis con anuncios", rent: "Alquiler", buy: "Compra",
};

export const COUNTRIES = ["ES", "MX", "AR", "CO", "CL", "PE", "US", "GB", "FR", "DE", "IT", "PT", "BR", "CA", "AU"];

const KEY = "aur.watchCountry";

/** The country to start with: the one chosen before, else the browser's region when it is in the list, else Spain. */
export function defaultCountry(locale: string | undefined, saved: string | null): string {
  if (saved && COUNTRIES.includes(saved)) return saved;
  const region = (locale ?? "").split(/[-_]/)[1]?.toUpperCase();
  return region && COUNTRIES.includes(region) ? region : "ES";
}

export function loadCountry(): string {
  let saved: string | null = null;
  try { saved = localStorage.getItem(KEY); } catch { /* storage blocked */ }
  return defaultCountry(typeof navigator !== "undefined" ? navigator.language : undefined, saved);
}

const ONLY_KEY = "aur.watchOnly";

/** Whether to list only the titles that are on a platform: on unless the person switched it off. */
export function loadOnlyAvailable(): boolean {
  try { return localStorage.getItem(ONLY_KEY) !== "0"; } catch { return true; }
}

export function saveOnlyAvailable(on: boolean): void {
  try { localStorage.setItem(ONLY_KEY, on ? "1" : "0"); } catch { /* it lasts until reload */ }
}

/** The query that makes the server annotate (and optionally filter) a list of titles for a country, and keep only the titles of some platforms. */
export function platformParams(country: string, onlyAvailable: boolean, providerIds?: number[]): Record<string, string> {
  return { country, only_available: onlyAvailable ? "true" : "false", ...(providerIds?.length ? { provider_id: providerIds.join(",") } : {}) };
}

/** The platforms chosen after pressing one: with none chosen (all of them, no filter) the first press picks just that one; later presses add to it or take
 *  it away, and taking the last one away is all of them again. */
export function choosePlatform(chosen: number[], id: number): number[] {
  if (chosen.length === 0) return [id];
  return chosen.includes(id) ? chosen.filter((x) => x !== id) : [...chosen, id];
}

export function saveCountry(code: string): void {
  try { localStorage.setItem(KEY, code); } catch { /* it lasts until reload */ }
}

/** The country's name in the panel's language; the code itself if the browser cannot name it. */
export function countryName(code: string, lang: string): string {
  try { return new Intl.DisplayNames([lang], { type: "region" }).of(code) ?? code; } catch { return code; }
}

/** The groups that have something, in display order. */
export function shownGroups(w: Watch): [WatchGroup, Provider[]][] {
  return GROUP_ORDER.flatMap((g) => (w.groups[g]?.length ? [[g, w.groups[g]!] as [WatchGroup, Provider[]]] : []));
}

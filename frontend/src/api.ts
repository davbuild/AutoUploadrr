import { getLang, t } from "./i18n";
import { validationDetail } from "./locales/validation";
type Role = "admin" | "user";
export interface User { id: number; email: string; role: Role; two_factor?: boolean }

export interface AuditRow { id: number; at: string; user: string; action: string; target: string; detail: string; ip: string }

export type JobStatus =
  | "queued" | "processing" | "awaiting_review"
  | "uploading" | "done" | "failed" | "cancelled" | "already_on_tracker" | "discarded";

interface TrackerResult { tracker: string; ok: boolean; url?: string | null; error?: string | null; existing?: boolean }

export interface PackItem { path: string; title: string; year?: number | null; tmdb_id?: number | null; platform?: string | null }

export interface Job {
  children?: number[];        // a folder asked to go up title by title: the ids of every job it made
  id: number;
  source: string;
  status: JobStatus;
  stage: string;
  progress: number;
  trackers: string[];
  adding?: string[] | null;   // trackers added to a finished job: the only ones its review is about
  anonymous: boolean;
  dry_run: boolean;
  review: boolean;
  series_mode?: SeriesMode;
  priority: number;
  output_path: string | null;
  release: { name: string; meta: { kind?: string; title: string; year?: number; resolution?: string; source?: string; release_type?: string | null; tmdb_id?: number | null; igdb_id?: number | null; platform?: string | null; platform_key?: string | null; poster_url?: string | null; overview?: string | null; is_pack?: boolean; pack_items?: PackItem[] }; mediainfo_text: string; screenshot_urls: string[]; description_overrides?: Record<string, string>; warnings?: string[] } | null;
  results: TrackerResult[];
  error: string | null;
  created_at: string;
  updated_at: string;
}

export type SeriesMode = "auto" | "pack" | "seasons" | "episodes" | "separate";

export interface LogEvent { id: number; level: string; stage: string; message: string; at: string }

export interface QueueState {
  paused: boolean; waiting: number;
  limits: { uploads: number }; active: { uploads: number };
}

export interface Stats {
  jobs: Record<JobStatus, number>;
  disk: { free: number; total: number; min_free: number };
}

export type ContentLayout = "Original" | "Subfolder" | "NoSubfolder";

type ArrSaved = { url: string; api_key_set: boolean; quality_profile_id: number; rename_before_upload: boolean; root_folder: string; move_to_library: boolean; tag: string; release_group: string } | null;

export interface SettingsView {
  tmdb_configured: boolean;
  game_platforms: { key: string; name: string; default_group: string }[];
  game_group_labels: Record<string, string>;
  game_preset: GamePreset;
  stock_ids: Record<"category_ids" | "type_ids" | "resolution_ids", Record<string, number>>;
  igdb_configured: boolean;
  igdb_client_id: string;
  image_hosts: { kind: string; api_key_set: boolean; needs_key: boolean }[];
  screenshots: number;
  screenshot_width: number;
  add_trailer: boolean;
  job_retention_days: number;
  watch_enabled: boolean;
  watch_dir: string;
  watch_trackers: string[];
  watch_anonymous: boolean;
  watch_dry_run: boolean;
  screenshot_tonemap: boolean;
  hook_path_maps: { source: string; target: string }[];
  max_uploads: number;
  qbit_import_enabled: boolean;
  qbit_import_category: string;
  qbit_import_trackers: string[];
  screenshot_optimize: boolean;
  min_free_gb: number;
  backup_enabled: boolean;
  backup_keep: number;
  backup_encrypt: boolean;
  backup_passphrase_set: boolean;
  tracker_retries: number;
  tracker_retry_delay: number;
  default_trackers: string[];
  game_variants: { key: string; label: string }[];
  game_variants_skip: string[];
  dupe_similarity: number;
  size_tolerance: number;
  use_global_sigs: boolean;
  global_sig: string;
  global_anon_sig: string;
  global_pr_sig: string;
  global_anon_pr_sig: string;
  description_template: string;
  description_placeholders: Record<string, string>;
  name_placeholders: Record<string, string>;
  name_template: string; name_template_disc: string; name_template_game: string;
  name_template_defaults: NameTemplates;
  qbit: {
    host: string; port: number; username: string; category: string | null; tags: string[]; password_set: boolean;
    verify_certificate: boolean; content_layout: ContentLayout | null; start_paused: boolean; torrent_storage_dir: string | null;
    seed_ratio_limit: number | null; seed_time_limit: number | null; seed_action: "none" | "pause";
  } | null;
  arr_auto_add: boolean;
  radarr: ArrSaved;
  sonarr: ArrSaved;
  romm: { url: string; token_set: boolean; library_path: string; upload_mode: "auto" | "game" | "platform"; auto_add: boolean; move_to_library: boolean } | null;
  telegram: {
    enabled: boolean; token_set: boolean; chat_id: string; link_base_url: string;
    notify_review: boolean; notify_done: boolean; notify_failed: boolean; interactive: boolean;
  };
  trackers: { name: string; base_url: string; api_key_set: boolean; announce_set: boolean; personal_release: boolean; anon: boolean; min_screenshots: number; has_signature: boolean; has_anon_signature: boolean; games: boolean }[];
}

export interface NameTemplates { name_template: string; name_template_disc: string; name_template_game: string }

/** One tracker as the editor needs it. The API key and passkey are never sent back. */
export interface TrackerDetail {
  name: string; base_url: string; api_key_set: boolean; announce_set: boolean;
  signature: string; anon_signature: string; pr_signature: string; anon_pr_signature: string;
  anon: boolean; personal_release: boolean; staff_flags: string[]; username: string; min_screenshots: number; source_tag: string | null;
  require_imdb: boolean; min_description_chars: number; max_name_length: number;
  banned_groups: string[]; name_pattern: string; scene_names: boolean; name_style: "dots" | "spaces"; description_template: string;
  name_template: string; name_template_disc: string; name_template_game: string; language_codes: Record<string, string>;
  screenshot_width: number; screenshot_links: boolean; require_direct_images: boolean; forbidden_file_chars: boolean; use_general_name: boolean;
  category_ids: Record<string, number>; type_ids: Record<string, number>; resolution_ids: Record<string, number>;
  game_category_ids: Record<string, number>; game_type_ids: Record<string, number>; game_groups: Record<string, string>; games: boolean;
}

export interface GamePreset { game_category_ids: Record<string, number>; game_type_ids: Record<string, number>; game_groups: Record<string, string> }

export interface IdCheckRow { key: string; id: number; status: "ok" | "mismatch" | "unknown"; found: string | null }

/** Result of «Probar» on a tracker: reachability, API key, and whether our ids mean what we think. */
export interface TrackerCheck {
  ok: boolean; reachable: boolean; authenticated: boolean | null; latency_ms: number | null; message: string;
  ids: { category: IdCheckRow[]; type: IdCheckRow[]; resolution: IdCheckRow[] } | null;
}

/** A personal API token as listed (the secret itself is only in the response that creates it). */
export interface ApiTokenInfo { id: number; name: string; prefix: string; created_at: string; last_used_at: string | null }

/** The backups listing: the copies, the one staged for the next start, and what the last start-up restore did. */
export interface BackupListing { items: Backup[]; pending: string | null; last_restore: { name: string; ok: boolean; message: string } | null }

/** What a batch action did to each job. */
export interface BatchResult { results: { id: number; ok: boolean; message: string }[]; done: number; failed: number }

/** Jobs on the same source; the first one is the oldest. */
export interface DuplicateGroup { source: string; jobs: { id: number; status: JobStatus; title: string | null; created_at: string }[] }

/** One line of the diagnostics run. */
export interface DiagnosticItem { id: string; group: string; name: string; status: "ok" | "warn" | "fail" | "skipped"; message: string; ms: number }

/** One line of the server log. */
export interface ServerLogLine { id: number; at: string; level: "INFO" | "WARNING" | "ERROR" | "CRITICAL"; logger: string; message: string }

/** One login of the signed-in person. */
export interface SessionInfo { id: string; device: string; ip: string; created_at: string; last_seen_at: string; current: boolean }

/** One database copy in <data>/backups. */
export interface Backup { name: string; size: number; created: string; encrypted: boolean }

/** A job folder (media or scratch) no job owns any more. */
export interface Leftover { kind: "media" | "work"; name: string; size: number; modified: string }

export interface ImportResult {
  imported_trackers: string[]; skipped: Record<string, string>; ignored: string[]; applied: string[];
  tmdb: boolean; image_hosts: string[]; qbit: boolean;
}

/**
 * The login lives in an HttpOnly cookie the server sets, so no script (including one injected into the page) can read it.
 * The browser sends it on its own; every request also carries this header, which the server requires for anything that
 * changes data and which another site cannot add. Before cookies, the token was kept in localStorage: forget that copy.
 */
const CSRF_HEADER = { "X-AUR-CSRF": "1" } as const;

export function forgetLegacyToken(): void {
  try { localStorage.removeItem("aur.token"); } catch { /* storage blocked: nothing to forget */ }
}

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

let onUnauthorized: () => void = () => {};
export const setUnauthorizedHandler = (fn: () => void) => { onUnauthorized = fn; };

const STATUS_TEXT: Record<number, string> = {
  400: "Petición incorrecta", 401: "No has iniciado sesión", 403: "No tienes permiso para hacer esto", 404: "No encontrado",
  405: "Método no permitido", 409: "Conflicto con el estado actual", 413: "El cuerpo es demasiado grande", 422: "Datos no válidos",
  429: "Demasiadas peticiones", 500: "Error interno del servidor", 502: "Respuesta incorrecta de un servicio externo",
  503: "El servidor no está disponible ahora mismo", 504: "El servidor tardó demasiado en responder",
};

/** What to show for an error status when the server sent no message of its own (a proxy's HTML page, for example). */
export const statusText = (status: number): string => STATUS_TEXT[status] ? t(STATUS_TEXT[status]) : t("Error {status}", { status });

/** The server's message, in Spanish (known ones are translated); a list of validation items is joined; otherwise the fallback. */
export function detail(body: unknown, fallback: string): string {
  const d = (body as { detail?: unknown })?.detail;
  if (typeof d === "string" && d.trim()) {                            // the server's own text; translated when it is a known one
    const whole = t(d);
    if (whole !== d || getLang() === "es") return whole;
    return validationDetail(d, (s) => t(s)) ?? whole;                 // validation errors: translated sentence by sentence
  }
  if (Array.isArray(d)) return d.map((x) => (x as { msg?: string }).msg ?? t("dato no válido")).join("; ");
  return fallback;
}

export const OFFLINE = "No se pudo conectar con el servidor. Comprueba que sigue en marcha y tu conexión.";

async function request(path: string, init: RequestInit & { json?: unknown } = {}): Promise<Response> {
  const headers = new Headers(init.headers);
  headers.set("X-AUR-CSRF", "1");
  if (init.json !== undefined) headers.set("Content-Type", "application/json");
  let res: Response;
  try {
    res = await fetch(`/api${path}`, {
      ...init,
      headers,
      body: init.json !== undefined ? JSON.stringify(init.json) : init.body,
    });
  } catch (e) {
    if (e instanceof DOMException && e.name === "AbortError") throw e;   // a request the page itself cancelled
    throw new ApiError(0, t(OFFLINE));                                     // the browser's own text is English ("Failed to fetch")
  }
  if (res.status === 401 && path !== "/auth/login") onUnauthorized();
  if (!res.ok) {
    const body = await res.json().catch(() => null);
    throw new ApiError(res.status, detail(body, statusText(res.status)));
  }
  return res;
}

export async function api<T = unknown>(path: string, init: RequestInit & { json?: unknown } = {}): Promise<T> {
  const res = await request(path, init);
  return res.status === 204 ? (undefined as T) : ((await res.json()) as T);
}

/** Run a request, and when the server paces it (429) wait the time it asks for and try again, up to 5 times. */
export async function whenPaced<T>(run: () => Promise<T>): Promise<T> {
  for (let attempt = 0; ; attempt++) {
    try {
      return await run();
    } catch (err) {
      if (!(err instanceof ApiError && err.status === 429) || attempt >= 5) throw err;
      const wait = Number(/(\d+) s/.exec(err.message)?.[1] ?? 10);
      await new Promise((resolve) => setTimeout(resolve, (wait + 1) * 1000));
    }
  }
}

export interface UploadedFile { path: string; name: string; size: number }

/** Send a file to the server as the request body, reporting progress (fetch cannot). Resolves with where it was saved. */
export function uploadFile(file: File, onProgress: (fraction: number) => void, signal?: AbortSignal): Promise<UploadedFile> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("PUT", `/api/uploads?name=${encodeURIComponent(file.name)}`);
    xhr.setRequestHeader("X-AUR-CSRF", "1");
    xhr.upload.onprogress = (e) => { if (e.lengthComputable) onProgress(e.loaded / e.total); };
    xhr.onerror = () => reject(new ApiError(0, t(OFFLINE)));
    xhr.onabort = () => reject(new DOMException("aborted", "AbortError"));
    xhr.onload = () => {
      let body: unknown = null;
      try { body = JSON.parse(xhr.responseText); } catch { /* not ours: a proxy's page */ }
      if (xhr.status === 401) onUnauthorized();
      if (xhr.status >= 200 && xhr.status < 300) resolve(body as UploadedFile);
      else reject(new ApiError(xhr.status, detail(body, statusText(xhr.status))));
    };
    signal?.addEventListener("abort", () => xhr.abort());
    xhr.send(file);
  });
}

/** Fetch a protected file with the session token and hand it to the browser as a download (a plain link cannot send the token). */
export async function downloadFile(path: string, filename: string): Promise<void> {
  const blob = await (await request(path)).blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url; a.download = filename;
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

/** A list endpoint that reports how many rows match in X-Total-Count (the rows may be one page of them). */
export async function apiList<T>(path: string): Promise<{ items: T[]; total: number }> {
  const res = await request(path);
  const items = (await res.json()) as T[];
  const total = Number(res.headers.get("X-Total-Count"));
  return { items, total: Number.isFinite(total) && total >= items.length ? total : items.length };
}

/** Follow a job's SSE stream with fetch, so the bearer token never appears in a URL. */
export function streamJob(
  id: number,
  handlers: { onLog: (e: LogEvent) => void; onState: (j: Job) => void; onEnd: () => void },
  after = 0,
): () => void {
  const ctrl = new AbortController();
  (async () => {
    try {
      const res = await fetch(`/api/jobs/${id}/stream?after=${after}`, {
        headers: CSRF_HEADER,
        signal: ctrl.signal,
      });
      if (!res.ok || !res.body) return;
      const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
      let buf = "";
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        buf += value;
        let idx;
        while ((idx = buf.indexOf("\n\n")) >= 0) {
          const block = buf.slice(0, idx);
          buf = buf.slice(idx + 2);
          let event = "message";
          let data = "";
          for (const line of block.split("\n")) {
            if (line.startsWith("event: ")) event = line.slice(7);
            else if (line.startsWith("data: ")) data += line.slice(6);
          }
          if (event === "log") handlers.onLog(JSON.parse(data));
          else if (event === "state") handlers.onState(JSON.parse(data));
          else if (event === "end") { handlers.onEnd(); return; }
        }
      }
    } catch (err) {
      if ((err as Error).name !== "AbortError") console.error("stream error", err);
    }
  })();
  return () => ctrl.abort();
}

/** Fetch the .torrent with the session and save it. */
export async function downloadTorrent(jobId: number, tracker: string): Promise<void> {
  const res = await fetch(`/api/jobs/${jobId}/torrents/${encodeURIComponent(tracker)}`, { headers: CSRF_HEADER }).catch(() => { throw new ApiError(0, t(OFFLINE)); });
  if (!res.ok) {
    const body = await res.json().catch(() => null);
    throw new ApiError(res.status, detail(body, t("No se pudo descargar el .torrent")));
  }
  const disposition = res.headers.get("content-disposition") ?? "";
  const named = disposition.match(/filename\*?=(?:UTF-8'')?"?([^";]+)"?/i);
  const filename = named ? decodeURIComponent(named[1]) : `${tracker}.torrent`;
  const url = URL.createObjectURL(await res.blob());
  const a = Object.assign(document.createElement("a"), { href: url, download: filename });
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

export const fmtBytes = (n: number) => {
  const u = ["B", "KB", "MB", "GB", "TB"];
  let i = 0;
  while (n >= 1024 && i < u.length - 1) { n /= 1024; i++; }
  return `${n.toFixed(n >= 10 || i === 0 ? 0 : 1)} ${u[i]}`;
};

export const ACTIVE: JobStatus[] = ["queued", "processing", "uploading"];
export const isFinished = (s: JobStatus) => s === "done" || s === "failed" || s === "cancelled" || s === "already_on_tracker" || s === "discarded";

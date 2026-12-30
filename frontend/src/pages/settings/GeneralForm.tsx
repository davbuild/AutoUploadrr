import { useEffect, useState, type FormEvent } from "react";
import { api, type ContentLayout, type SettingsView } from "../../api";
import { SigField } from "./fields";
import { ArrSettings, arrForm, arrPayload } from "./ArrSettings";
import { RommSettings, rommForm, rommPayload } from "./RommSettings";
import { Backups, Diagnostics, Leftovers, RotateKey, ServerLog } from "./Maintenance";
import BBCodeEditor from "../../BBCodeEditor";
import { t } from "../../i18n";
import { TrackerIcon } from "../../TrackerIcon";

interface HostRow { kind: string; api_key: string; key_set: boolean }

const HOST_LABELS: Record<string, { name: string; needsKey: boolean }> = {
  imgbb: { name: "imgbb", needsKey: true },
  lensdump: { name: "Lensdump", needsKey: true },
  ptscreens: { name: "PTScreens", needsKey: true },
  oeimg: { name: "OEImg", needsKey: true },
  ptpimg: { name: "PTPImg", needsKey: true },
  pixhost: { name: "Pixhost", needsKey: false },
  imgbox: { name: "imgbox", needsKey: false },
};

// ---- everything that is not a tracker: one form, one save -----------------------------------------

export function GeneralForm({ s, tab, onSaved, onError }: { s: SettingsView; tab: string; onSaved: (v: SettingsView) => void; onError: (m: string) => void }) {
  const [tmdb, setTmdb] = useState("");
  const [igdbId, setIgdbId] = useState(s.igdb_client_id);
  const [igdbSecret, setIgdbSecret] = useState("");
  const [shots, setShots] = useState(s.screenshots);
  const [width, setWidth] = useState(s.screenshot_width);
  const [tonemap, setTonemap] = useState(s.screenshot_tonemap);
  const [optimize, setOptimize] = useState(s.screenshot_optimize);
  const [maxUp, setMaxUp] = useState(s.max_uploads);
  const [pathMaps, setPathMaps] = useState(s.hook_path_maps.map((m) => `${m.source} => ${m.target}`).join("\n"));
  const [trailer, setTrailer] = useState(s.add_trailer);
  const [watch, setWatch] = useState({
    enabled: s.watch_enabled, dir: s.watch_dir, trackers: s.watch_trackers, anon: s.watch_anonymous, dry: s.watch_dry_run,
  });
  const [qimp, setQimp] = useState({ enabled: s.qbit_import_enabled, category: s.qbit_import_category, trackers: s.qbit_import_trackers });
  const [qimpMsg, setQimpMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [qimpStatus, setQimpStatus] = useState<{ last_scan: string | null; waiting: number; created_total: number; skipped: string[]; error: string | null; importing: boolean } | null>(null);
  useEffect(() => { api<typeof qimpStatus>("/settings/qbit-import/status").then(setQimpStatus).catch(() => setQimpStatus(null)); }, []);
  const [watchMsg, setWatchMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [watchStatus, setWatchStatus] = useState<{ last_scan: string | null; waiting: number; created_total: number; error: string | null; watching: boolean } | null>(null);
  useEffect(() => { api<typeof watchStatus>("/settings/watch/status").then(setWatchStatus).catch(() => setWatchStatus(null)); }, []);
  const [retention, setRetention] = useState(s.job_retention_days);
  const [cleanMsg, setCleanMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [minFree, setMinFree] = useState(s.min_free_gb);
  const [backupOn, setBackupOn] = useState(s.backup_enabled);
  const [backupKeep, setBackupKeep] = useState(s.backup_keep);
  const [backupEncrypt, setBackupEncrypt] = useState(s.backup_encrypt);
  const [backupPass, setBackupPass] = useState("");   // only what is typed now: the saved one is never sent back
  const [retries, setRetries] = useState(s.tracker_retries);
  const [retryDelay, setRetryDelay] = useState(s.tracker_retry_delay);
  const [similarity, setSimilarity] = useState(s.dupe_similarity);
  const [tolerance, setTolerance] = useState(s.size_tolerance);
  const [defaults, setDefaults] = useState<string[]>(s.default_trackers);
  const [skipVariants, setSkipVariants] = useState<string[]>(s.game_variants_skip);
  const [hosts, setHosts] = useState<HostRow[]>(() => s.image_hosts.map((h) => ({ kind: h.kind, api_key: "", key_set: h.api_key_set })));
  const [radarr, setRadarr] = useState(() => arrForm(s.radarr, "radarr"));
  const [sonarr, setSonarr] = useState(() => arrForm(s.sonarr, "sonarr"));
  const [romm, setRomm] = useState(() => rommForm(s.romm));
  const [arrAuto, setArrAuto] = useState(s.arr_auto_add);
  const [useQbit, setUseQbit] = useState(Boolean(s.qbit));
  const [q, setQ] = useState({
    host: s.qbit?.host ?? "http://", port: s.qbit?.port ?? 8080, username: s.qbit?.username ?? "", password: "",
    category: s.qbit?.category ?? "", tags: (s.qbit?.tags ?? []).join(", "),
    verify: s.qbit?.verify_certificate ?? true, layout: (s.qbit?.content_layout ?? "") as ContentLayout | "",
    storage: s.qbit?.torrent_storage_dir ?? "", paused: s.qbit?.start_paused ?? false,
    ratio: s.qbit?.seed_ratio_limit == null ? "" : String(s.qbit.seed_ratio_limit),
    minutes: s.qbit?.seed_time_limit == null ? "" : String(s.qbit.seed_time_limit),
    action: (s.qbit?.seed_action ?? "none") as "none" | "pause",
  });
  const [tg, setTg] = useState({
    enabled: s.telegram.enabled, token: "", forget: false, chat: s.telegram.chat_id, link: s.telegram.link_base_url,
    review: s.telegram.notify_review, done: s.telegram.notify_done, failed: s.telegram.notify_failed, interactive: s.telegram.interactive,
  });
  const [tgResult, setTgResult] = useState<{ ok: boolean; text: string } | null>(null);
  const [tgChats, setTgChats] = useState<{ id: string; type: string; name: string }[] | null>(null);
  const [tgBusy, setTgBusy] = useState(false);
  const [useGlobal, setUseGlobal] = useState(s.use_global_sigs);
  const [descTemplate, setDescTemplate] = useState(s.description_template);
  const [names, setNames] = useState({ name_template: s.name_template, name_template_disc: s.name_template_disc, name_template_game: s.name_template_game });
  const [sigs, setSigs] = useState({ sig: s.global_sig, anon: s.global_anon_sig, pr: s.global_pr_sig, anonPr: s.global_anon_pr_sig });
  const [busy, setBusy] = useState(false);

  const move = (i: number, d: -1 | 1) =>
    setHosts((hs) => {
      const j = i + d;
      if (j < 0 || j >= hs.length) return hs;
      const next = [...hs];
      [next[i], next[j]] = [next[j], next[i]];
      return next;
    });
  const unusedHosts = Object.keys(HOST_LABELS).filter((k) => !hosts.some((h) => h.kind === k));
  const toggleDefault = (n: string) => setDefaults((d) => (d.includes(n) ? d.filter((x) => x !== n) : [...d, n]));

  // Try Telegram with what is on screen, before saving anything.
  async function probe(kind: "test" | "chats") {
    setTgBusy(true);
    setTgResult(null);
    try {
      const body = { bot_token: tg.token || null, chat_id: tg.chat || null };
      if (kind === "test") {
        await api(`/settings/telegram/test`, { method: "POST", json: body });
        setTgResult({ ok: true, text: t("Mensaje de prueba enviado. Mira tu Telegram.") });
      } else {
        const chats = await api<{ id: string; type: string; name: string }[]>(`/settings/telegram/chats`, { method: "POST", json: body });
        setTgChats(chats);
        if (chats.length === 0) setTgResult({ ok: false, text: t("Aún no hay chats. Escribe /start a tu bot en Telegram y pulsa de nuevo.") });
      }
    } catch (err) {
      setTgResult({ ok: false, text: (err as Error).message });
    } finally {
      setTgBusy(false);
    }
  }

  async function watchAction(kind: "scan" | "forget") {
    setWatchMsg(null);
    try {
      if (kind === "scan") {
        const r = await api<{ created: number[]; waiting: number; known: number; error: string | null }>("/settings/watch/scan", { method: "POST" });
        setWatchMsg(r.error ? { ok: false, text: r.error }
          : { ok: true, text: t("{createdCount} trabajo(s) nuevo(s), {waiting} esperando a que terminen de copiarse, {known} ya vistos.", { createdCount: r.created.length, waiting: r.waiting, known: r.known }) });
      } else {
        const r = await api<{ forgotten: number }>("/settings/watch/forget", { method: "POST" });
        setWatchMsg({ ok: true, text: t("Olvidados {forgotten} archivo(s): la próxima revisión los recogerá otra vez.", { forgotten: r.forgotten }) });
      }
      setWatchStatus(await api<typeof watchStatus>("/settings/watch/status"));
    } catch (err) {
      setWatchMsg({ ok: false, text: (err as Error).message });
    }
  }

  async function qimpAction(action: "scan" | "forget") {
    setQimpMsg(null);
    try {
      const r = await api<{ created?: number[]; waiting?: number; known?: number; skipped?: string[]; error?: string | null; forgotten?: number }>(
        `/settings/qbit-import/${action}`, { method: "POST" });
      if (action === "forget") setQimpMsg({ ok: true, text: t("Olvidados {n} torrent(s): los que sigan en la categoría se ofrecerán de nuevo.", { n: r.forgotten ?? 0 }) });
      else if (r.error) setQimpMsg({ ok: false, text: r.error });
      else setQimpMsg({ ok: true, text: t("{created} trabajo(s) creados, {waiting} sin terminar, {known} ya importados", { created: r.created?.length ?? 0, waiting: r.waiting ?? 0, known: r.known ?? 0 }) + (r.skipped?.length ? ", " + t("{n} no importables", { n: r.skipped.length }) : "") + "." });
      setQimpStatus(await api<typeof qimpStatus>("/settings/qbit-import/status"));
    } catch (err) {
      setQimpMsg({ ok: false, text: (err as Error).message });
    }
  }

  async function cleanNow() {
    if (!confirm(t("¿Borrar ahora el historial de los trabajos terminados con más de {retention} días? Los vídeos no se tocan.", { retention }))) return;
    setCleanMsg(null);
    try {
      const r = await api<{ deleted: number; days: number }>("/settings/cleanup", { method: "POST", json: { days: retention } });
      setCleanMsg({ ok: true, text: r.deleted === 0 ? t("No había nada que borrar.") : t("Se han borrado {deleted} trabajo(s) de hace más de {days} días.", { deleted: r.deleted, days: r.days }) });
    } catch (err) {
      setCleanMsg({ ok: false, text: (err as Error).message });
    }
  }

  async function save(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      const json: Record<string, unknown> = {
        telegram: {
          enabled: tg.enabled, bot_token: tg.token || null, forget_token: tg.forget, chat_id: tg.chat.trim(),
          notify_review: tg.review, notify_done: tg.done, notify_failed: tg.failed, link_base_url: tg.link.trim(), interactive: tg.interactive,
        },
        screenshots: shots, screenshot_width: width, screenshot_tonemap: tonemap, screenshot_optimize: optimize, max_uploads: maxUp,
        hook_path_maps: parsePathMaps(pathMaps), add_trailer: trailer,
        min_free_gb: minFree,
        backup_enabled: backupOn, backup_keep: backupKeep, backup_encrypt: backupEncrypt,
        ...(backupPass ? { backup_passphrase: backupPass } : {}), tracker_retries: retries, tracker_retry_delay: retryDelay, job_retention_days: retention,
        qbit_import_enabled: qimp.enabled, qbit_import_category: qimp.category.trim(), qbit_import_trackers: qimp.trackers,
        watch_enabled: watch.enabled, watch_dir: watch.dir.trim(), watch_trackers: watch.trackers,
        watch_anonymous: watch.anon, watch_dry_run: watch.dry,
        dupe_similarity: similarity, size_tolerance: tolerance, default_trackers: defaults, game_variants_skip: skipVariants,
        image_hosts: hosts.map((h) => ({ kind: h.kind, api_key: h.api_key || null })),
        ...names, description_template: descTemplate, use_global_sigs: useGlobal, global_sig: sigs.sig, global_anon_sig: sigs.anon,
        global_pr_sig: sigs.pr, global_anon_pr_sig: sigs.anonPr,
      };
      if (tmdb) json.tmdb_api_key = tmdb;
      if (igdbId.trim() !== s.igdb_client_id) json.igdb_client_id = igdbId.trim();
      if (igdbSecret) json.igdb_client_secret = igdbSecret;
      Object.assign(json, arrPayload("radarr", radarr), arrPayload("sonarr", sonarr), rommPayload(romm), { arr_auto_add: arrAuto });
      if (useQbit) {
        json.qbit = {
          host: q.host, port: Number(q.port), username: q.username, password: q.password || null,
          category: q.category || null, tags: q.tags.split(",").map((entry) => entry.trim()).filter(Boolean),
          verify_certificate: q.verify, content_layout: q.layout || null, start_paused: q.paused, torrent_storage_dir: q.storage || null,
          seed_ratio_limit: q.ratio.trim() === "" ? null : Number(q.ratio),
          seed_time_limit: q.minutes.trim() === "" ? null : Math.round(Number(q.minutes)), seed_action: q.action,
        };
      } else {
        json.clear_qbit = true;
      }
      onSaved(await api<SettingsView>("/settings/general", { method: "PUT", json }));
    } catch (err) {
      onError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={save} className="settings-form" data-active={tab} noValidate>
      <section className="card form" data-tab="general">
        <h3 className="set-h-first">{t("General")}</h3>
        <label>{t("Clave API de TMDb")} {s.tmdb_configured && <span className="tag ok">{t("configurada")}</span>}
          <input type="password" value={tmdb} onChange={(e) => setTmdb(e.target.value)} autoComplete="off"
                 placeholder={s.tmdb_configured ? t("•••• (vacío para conservarla)") : t("v3 (32 caracteres) o token de lectura v4")} />
        </label>
        <div className="grid2">
          <label>{t("IGDB: Client ID (juegos)")} {s.igdb_configured && <span className="tag ok">{t("configurada")}</span>}
            <input value={igdbId} onChange={(e) => setIgdbId(e.target.value)} autoComplete="off" placeholder={t("De una app de Twitch (dev.twitch.tv)")} />
          </label>
          <label>{t("IGDB: secreto del cliente")}
            <input type="password" value={igdbSecret} onChange={(e) => setIgdbSecret(e.target.value)} autoComplete="off"
                   placeholder={s.igdb_configured ? t("•••• (vacío para conservarla)") : t("Secreto de la app de Twitch")} />
          </label>
        </div>
        <div className="grid2">
          <label>{t("Capturas por release (0–12)")}
            <input type="number" min={0} max={12} value={shots} onChange={(e) => setShots(Number(e.target.value))} />
          </label>
          <label>{t("Ancho de las capturas en la descripción (px)")}
            <input type="number" min={100} max={1200} step={10} value={width} onChange={(e) => setWidth(Number(e.target.value))} />
          </label>
        </div>
        <label className="inline"><input type="checkbox" checked={optimize} onChange={(e) => setOptimize(e.target.checked)} /> {t("Optimizar las capturas (PNG más pequeños, exactamente la misma imagen)")}</label>
        <label className="inline"><input type="checkbox" checked={tonemap} onChange={(e) => setTonemap(e.target.checked)} /> {t("Convertir a SDR las capturas de vídeos HDR (tone-mapping), para que no salgan apagadas")}</label>
        <label className="inline"><input type="checkbox" checked={trailer} onChange={(e) => setTrailer(e.target.checked)} /> {t("Añadir el tráiler de YouTube (el de TMDb) a la descripción")}</label>
        <div className="grid2">
          <label>{t("Similitud de nombre para dar por duplicado (%)")}
            <input type="number" min={50} max={100} value={similarity} onChange={(e) => setSimilarity(Number(e.target.value))} />
            <span className="hint">{t("100 = mismo nombre exacto (sin puntuación ni mayúsculas).")}</span>
          </label>
          <label>{t("Tolerancia de tamaño (%)")}
            <input type="number" min={0} max={50} step={0.5} value={tolerance} onChange={(e) => setTolerance(Number(e.target.value))} />
            <span className="hint">{t("Si un release del mismo título pesa casi lo mismo, se avisa como duplicado. 0 = desactivado.")}</span>
          </label>
        </div>
        <fieldset>
          <legend>{t("Trackers marcados por defecto en «Nuevo job»")}</legend>
          {s.trackers.length === 0 ? <p className="muted small">{t("Añade primero algún tracker.")}</p> : (
            <div className="chips">
              {s.trackers.map((entry) => (
                <label key={entry.name} className={`chip ${defaults.includes(entry.name) ? "on" : ""}`}>
                  <input type="checkbox" checked={defaults.includes(entry.name)} onChange={() => toggleDefault(entry.name)} /> <TrackerIcon name={entry.name} />{entry.name}
                </label>
              ))}
            </div>
          )}
        </fieldset>
        <fieldset>
          <legend>{t("Variantes de juego que no se suben a los trackers")}</legend>
          <div className="chips">
            {s.game_variants.map((v) => (
              <label key={v.key} className={`chip ${skipVariants.includes(v.key) ? "on" : ""}`}>
                <input type="checkbox" checked={skipVariants.includes(v.key)} onChange={() => setSkipVariants((d) => (d.includes(v.key) ? d.filter((x) => x !== v.key) : [...d, v.key]))} /> {v.label}
              </label>
            ))}
          </div>
          <p className="muted small">{t("Se preparan y van a RomM igualmente; en el trabajo, «Subir de todos modos» las sube. Un lote («Cada película o juego por separado») descarta cada archivo por su nombre, p. ej. «(Beta)» o «(Proto 1)».")}</p>
        </fieldset>
      </section>

      <section className="card form" data-tab="cola">
        <h3 className="set-h-first">{t("Espacio en disco")}</h3>
        <label>{t("Espacio libre mínimo (GB)")}
          <input type="number" min={0} max={100000} step={1} value={minFree} onChange={(e) => setMinFree(Math.max(0, Number(e.target.value) || 0))} className="set-w160" />
          <span className="hint">{t("No se aceptan subidas desde el navegador que dejen el disco con menos libre que esto. 0 lo desactiva.")}</span>
        </label>
      </section>

      <section className="card form" data-tab="integraciones">
        <h3 className="set-h-first">{t("Hosts de imágenes")}</h3>
        <p className="hint set-flush">{t("Se prueban en orden hasta que uno funcione.")}</p>
        {hosts.length === 0 && <p className="muted small set-flush">{t("Sin hosts: los releases se publicarán sin capturas.")}</p>}
        {hosts.map((h, i) => (
          <div className="host-row" key={h.kind}>
            <strong>{i + 1}. {HOST_LABELS[h.kind]?.name ?? h.kind}</strong>
            {HOST_LABELS[h.kind]?.needsKey ? (
              <input type="password" value={h.api_key} autoComplete="off" aria-label={t("API key de {kind}", { kind: h.kind })}
                     placeholder={h.key_set ? t("•••• (vacío para conservarla)") : "API key"}
                     onChange={(e) => setHosts((hs) => hs.map((x) => (x.kind === h.kind ? { ...x, api_key: e.target.value } : x)))} />
            ) : <span className="muted small">{t("sin clave")}</span>}
            <button type="button" className="ghost" onClick={() => move(i, -1)} disabled={i === 0} aria-label={t("Subir")}>↑</button>
            <button type="button" className="ghost" onClick={() => move(i, 1)} disabled={i === hosts.length - 1} aria-label={t("Bajar")}>↓</button>
            <button type="button" className="ghost danger" onClick={() => setHosts((hs) => hs.filter((x) => x.kind !== h.kind))} aria-label={t("Quitar")}>✕</button>
          </div>
        ))}
        {unusedHosts.length > 0 && (
          <select value="" aria-label={t("Añadir host de imágenes")} className="set-w-auto"
                  onChange={(e) => e.target.value && setHosts((hs) => [...hs, { kind: e.target.value, api_key: "", key_set: false }])}>
            <option value="">{t("+ Añadir host…")}</option>
            {unusedHosts.map((k) => <option key={k} value={k}>{HOST_LABELS[k].name}</option>)}
          </select>
        )}
      </section>

      <section className="card form" data-tab="integraciones">
        <h3 className="set-h-first">{t("Cliente de torrents (qBittorrent)")}</h3>
        <label className="inline"><input type="checkbox" checked={useQbit} onChange={(e) => setUseQbit(e.target.checked)} /> {t("Sembrar en qBittorrent tras subir")}</label>
        {useQbit && (
          <>
            <div className="grid2">
              <label>{t("URL")}<input value={q.host} onChange={(e) => setQ({ ...q, host: e.target.value })} placeholder="http://192.168.1.10" /></label>
              <label>{t("Puerto")}<input type="number" value={q.port} onChange={(e) => setQ({ ...q, port: Number(e.target.value) })} /></label>
              <label>{t("Usuario")}<input value={q.username} onChange={(e) => setQ({ ...q, username: e.target.value })} autoComplete="off" /></label>
              <label>{t("Contraseña")} {s.qbit?.password_set && <span className="tag ok">{t("guardada")}</span>}
                <input type="password" value={q.password} onChange={(e) => setQ({ ...q, password: e.target.value })} autoComplete="new-password" placeholder={s.qbit?.password_set ? t("•••• (vacío para conservarla)") : ""} />
              </label>
              <label>{t("Categoría")}<input value={q.category} onChange={(e) => setQ({ ...q, category: e.target.value })} /></label>
              <label>{t("Etiquetas (separadas por comas)")}<input value={q.tags} onChange={(e) => setQ({ ...q, tags: e.target.value })} />
                <span className="hint">{t("Además se añade una etiqueta con el nombre de cada tracker.")}</span></label>
              <label>{t("Diseño del contenido")}
                <select value={q.layout} onChange={(e) => setQ({ ...q, layout: e.target.value as ContentLayout | "" })}>
                  <option value="">{t("Predeterminado de qBittorrent")}</option>
                  <option value="Original">{t("Original")}</option>
                  <option value="Subfolder">{t("Crear subcarpeta")}</option>
                  <option value="NoSubfolder">{t("No crear subcarpeta")}</option>
                </select>
              </label>
              <label>{t("Guardar copia de cada .torrent en")}
                <input value={q.storage} onChange={(e) => setQ({ ...q, storage: e.target.value })} placeholder="/media/torrents" />
                <span className="hint">{t("Ruta dentro del contenedor. Vacío = no copiar.")}</span></label>
              <label>{t("Límite de ratio al sembrar")}
                <input type="number" min={0} step="0.1" value={q.ratio} onChange={(e) => setQ({ ...q, ratio: e.target.value })} placeholder="2" />
                <span className="hint">{t("Ratio que el torrent debe alcanzar antes de que qBittorrent deje de sembrarlo. Vacío = no tocar lo que tenga qBittorrent.")}</span></label>
              <label>{t("Tiempo máximo de siembra (minutos)")}
                <input type="number" min={0} step="1" value={q.minutes} onChange={(e) => setQ({ ...q, minutes: e.target.value })} placeholder="10080" />
                <span className="hint">{t("Minutos que se siembra cada torrent como máximo (10080 = una semana). Vacío = no tocar lo que tenga qBittorrent.")}</span></label>
              <label>{t("Al alcanzar un límite")}
                <select value={q.action} onChange={(e) => setQ({ ...q, action: e.target.value as "none" | "pause" })}>
                  <option value="none">{t("Nada (la acción global de qBittorrent)")}</option>
                  <option value="pause">{t("Pausar el torrent")}</option>
                </select>
                <span className="hint">{t("Solo se aplica si pones un límite. Si qBittorrent no responde, se avisa en el registro del trabajo y la subida sigue.")}</span></label>
            </div>
            <label className="inline"><input type="checkbox" checked={q.paused} onChange={(e) => setQ({ ...q, paused: e.target.checked })} /> {t("Añadir los torrents en pausa (por defecto se añaden activos y empiezan a sembrar)")}</label>
            <label className="inline"><input type="checkbox" checked={q.verify} onChange={(e) => setQ({ ...q, verify: e.target.checked })} /> {t("Verificar el certificado HTTPS de la WebUI (desmárcalo si es autofirmado)")}</label>
          </>
        )}
      </section>

      <section className="card form" data-tab="avisos">
        <h3 className="set-h-first">{t("Notificaciones (Telegram)")}</h3>
        <label className="inline"><input type="checkbox" checked={tg.enabled} onChange={(e) => setTg({ ...tg, enabled: e.target.checked })} /> {t("Avisarme por Telegram")}</label>
        <p className="hint set-flush">
          {t("1) Habla con")} <strong>{t("@BotFather")}</strong>{t(", envía")} <code>/newbot</code> {t("y copia el token. 2) Escribe")} <code>/start</code> {t("a tu bot nuevo. 3) Pega el token aquí y pulsa «Detectar chat».")}
        </p>
        <div className="grid2">
          <label>{t("Token del bot")} {s.telegram.token_set && !tg.forget && <span className="tag ok">{t("guardado")}</span>}
            <input type="password" value={tg.token} autoComplete="off" spellCheck={false}
                   onChange={(e) => { setTg({ ...tg, token: e.target.value }); setTgChats(null); }}
                   placeholder={s.telegram.token_set ? t("•••• (vacío para conservarlo)") : t("123456789:AA…")} />
          </label>
          <label>{t("Chat ID")}
            <input value={tg.chat} onChange={(e) => setTg({ ...tg, chat: e.target.value })} placeholder={t("p. ej. 123456789, -100… o @canal")} spellCheck={false} />
          </label>
        </div>
        {s.telegram.token_set && (
          <label className="inline small"><input type="checkbox" checked={tg.forget} onChange={(e) => setTg({ ...tg, forget: e.target.checked })} /> {t("Olvidar el token guardado al guardar")}</label>
        )}
        <div className="row set-row-flush">
          <button type="button" className="ghost" disabled={tgBusy || (!tg.token && !s.telegram.token_set)} onClick={() => probe("chats")}>{t("Detectar chat")}</button>
          <button type="button" className="ghost" disabled={tgBusy || (!tg.token && !s.telegram.token_set) || (!tg.chat && !s.telegram.chat_id)} onClick={() => probe("test")}>{t("Enviar mensaje de prueba")}</button>
          {tgBusy && <span className="muted small">{t("Consultando Telegram…")}</span>}
        </div>
        {tgChats && tgChats.length > 0 && (
          <div className="chips" aria-label={t("Chats detectados")}>
            {tgChats.map((c) => (
              <button key={c.id} type="button" className="chip" onClick={() => setTg({ ...tg, chat: c.id })}>
                {c.name || c.type} · <code>{c.id}</code>
              </button>
            ))}
          </div>
        )}
        {tgResult && <p className={tgResult.ok ? "ok set-flush" : "error set-flush"} role="status">{tgResult.text}</p>}
        <fieldset>
          <legend>{t("Avisar cuando…")}</legend>
          <div className="chips">
            <label className={`chip ${tg.review ? "on" : ""}`}><input type="checkbox" checked={tg.review} onChange={(e) => setTg({ ...tg, review: e.target.checked })} /> {t("un trabajo espera tu revisión")}</label>
            <label className={`chip ${tg.done ? "on" : ""}`}><input type="checkbox" checked={tg.done} onChange={(e) => setTg({ ...tg, done: e.target.checked })} /> {t("se complete")}</label>
            <label className={`chip ${tg.failed ? "on" : ""}`}><input type="checkbox" checked={tg.failed} onChange={(e) => setTg({ ...tg, failed: e.target.checked })} /> {t("falle")}</label>
          </div>
        </fieldset>
        <label className="inline"><input type="checkbox" checked={tg.interactive} onChange={(e) => setTg({ ...tg, interactive: e.target.checked })} /> {t("Controlar los trabajos desde el bot")}</label>
        <span className="hint">{t("Aprobar, cancelar, reintentar y elegir el formato con botones, y /trabajos para ver el estado. Solo obedece al chat indicado arriba (un número, mejor un chat privado con el bot).")}</span>
        <label>{t("Dirección del panel (para poner un enlace en el mensaje)")}
          <input value={tg.link} onChange={(e) => setTg({ ...tg, link: e.target.value })} placeholder="http://192.168.1.10:8000" spellCheck={false} />
          <span className="hint">{t("Vacío = el mensaje no lleva enlace. Debe poder abrirse desde donde lees Telegram.")}</span>
        </label>
        <p className="hint set-flush">{t("El token se guarda cifrado y no se vuelve a mostrar. Los avisos no incluyen claves.")}</p>
      </section>

      <section className="card form" data-tab="general">
        <h3 className="set-h-first">{t("Plantilla de la descripción")}</h3>
        <p className="hint set-flush">
          {t("Cómo se genera la descripción de un release cuando no la escribes tú. Vacía = el formato de siempre (sinopsis, tráiler y capturas). Cada tracker puede tener la suya en su ficha. Lo que escribas a mano en la revisión siempre manda sobre la plantilla.")}
        </p>
        <TemplateField value={descTemplate} onChange={setDescTemplate} placeholders={s.description_placeholders}
                       example={"[center][b]{title} ({year})[/b][/center]\n\n{poster}\n\n{overview}\n\n{trailer}\n\n{screenshots}"} />
      </section>

      <section className="card form" data-tab="general">
        <h3 className="set-h-first">{t("Plantilla del nombre")}</h3>
        <p className="hint set-flush">
          {t("Cómo se escribe el nombre que reciben los trackers sin plantilla propia. Vacía = el nombre de siempre. Los huecos vacíos no dejan espacios dobles ni corchetes sueltos.")}
        </p>
        <div className="row">
          <button type="button" className="ghost" onClick={() => setNames(s.name_template_defaults)}>{t("Rellenar con el orden recomendado")}</button>
        </div>
        <label>{t("Plantilla: Encode, WEB-DL, WEBRip y HDTV")}<input value={names.name_template} maxLength={400} onChange={(e) => setNames({ ...names, name_template: e.target.value })} spellCheck={false} /></label>
        <label>{t("Plantilla: disco completo y Remux")}<input value={names.name_template_disc} maxLength={400} onChange={(e) => setNames({ ...names, name_template_disc: e.target.value })} spellCheck={false} /></label>
        <label>{t("Plantilla: juegos")}<input value={names.name_template_game} maxLength={400} onChange={(e) => setNames({ ...names, name_template_game: e.target.value })} spellCheck={false} /></label>
        <span className="hint">{t("Datos disponibles:")} {Object.entries(s.name_placeholders).map(([k, v]) => `{${k}} ${v}`).join(" · ")}</span>
      </section>

      <section className="card form" data-tab="general">
        <h3 className="set-h-first">{t("Firmas globales")}</h3>
        <label className="inline"><input type="checkbox" checked={useGlobal} onChange={(e) => setUseGlobal(e.target.checked)} /> {t("Usar estas firmas en todos los trackers (sustituyen a las de cada uno)")}</label>
        <div className="grid2">
          <SigField label={t("Firma")} value={sigs.sig} onChange={(v) => setSigs({ ...sigs, sig: v })} />
          <SigField label={t("Firma anónima")} value={sigs.anon} onChange={(v) => setSigs({ ...sigs, anon: v })} />
          <SigField label={t("Firma de release personal")} value={sigs.pr} onChange={(v) => setSigs({ ...sigs, pr: v })} />
          <SigField label={t("Firma anónima de release personal")} value={sigs.anonPr} onChange={(v) => setSigs({ ...sigs, anonPr: v })} />
        </div>
        {!useGlobal && <p className="hint set-flush">{t("Desactivadas: cada tracker usa las suyas (se editan en su ficha).")}</p>}
      </section>

      <section className="card form" data-tab="automatizacion">
        <h3 className="set-h-first">{t("Carpeta vigilada")}</h3>
        <label className="inline"><input type="checkbox" checked={watch.enabled} onChange={(e) => setWatch({ ...watch, enabled: e.target.checked })} /> {t("Crear un trabajo por cada archivo o carpeta que aparezca en esta carpeta")}</label>
        <p className="hint set-flush">
          {t("Cada 30 segundos se revisa. Espera a que el archivo lleve un minuto sin cambiar (para no coger copias a medias) e ignora archivos ocultos, parciales (")}<code>.part</code>, <code>.!qB</code>{t("…), enlaces simbólicos y lo que no sea vídeo.")} <strong>{t("Los trabajos creados siempre esperan tu revisión: nunca sube nada solo.")}</strong>
        </p>
        <label>{t("Carpeta (dentro de las carpetas de medios)")}
          <input value={watch.dir} onChange={(e) => setWatch({ ...watch, dir: e.target.value })} placeholder="/media/inbox" spellCheck={false} />
          <span className="hint">{t("Si solo falta el último nivel, se crea al guardar.")}</span>
        </label>
        <fieldset>
          <legend>{t("Trackers de estos trabajos (si no eliges, los marcados por defecto en General)")}</legend>
          {s.trackers.length === 0 ? <p className="muted small">{t("Añade primero algún tracker.")}</p> : (
            <div className="chips">
              {s.trackers.map((entry) => (
                <label key={entry.name} className={`chip ${watch.trackers.includes(entry.name) ? "on" : ""}`}>
                  <input type="checkbox" checked={watch.trackers.includes(entry.name)}
                         onChange={() => setWatch({ ...watch, trackers: watch.trackers.includes(entry.name) ? watch.trackers.filter((x) => x !== entry.name) : [...watch.trackers, entry.name] })} /> <TrackerIcon name={entry.name} />{entry.name}
                </label>
              ))}
            </div>
          )}
        </fieldset>
        <label className="inline"><input type="checkbox" checked={watch.anon} onChange={(e) => setWatch({ ...watch, anon: e.target.checked })} /> {t("Marcar estos trabajos como subida anónima")}</label>
        <label className="inline"><input type="checkbox" checked={watch.dry} onChange={(e) => setWatch({ ...watch, dry: e.target.checked })} /> {t("Prueba (dry-run): prepara todo pero no sube nada")}</label>
        <div className="row set-row-flush">
          <button type="button" className="ghost" disabled={!s.watch_enabled} onClick={() => watchAction("scan")}
                  title={s.watch_enabled ? undefined : t("Guarda los ajustes con la carpeta activada primero")}>{t("Escanear ahora")}</button>
          <button type="button" className="ghost" onClick={() => watchAction("forget")}>{t("Olvidar lo ya visto")}</button>
          {watchMsg && <span className={watchMsg.ok ? "ok small" : "error small"} role="status">{watchMsg.text}</span>}
        </div>
        {watchStatus?.watching && (
          <p className="hint set-flush">
            {watchStatus.error ? <span className="error">{t("Problema:")} {watchStatus.error}</span>
              : <>{t("Vigilando. Última revisión:")} {watchStatus.last_scan ? new Date(watchStatus.last_scan).toLocaleTimeString("es") : t("aún no")} · {watchStatus.waiting} esperando · {watchStatus.created_total} trabajo(s) creados desde que arrancó.</>}
          </p>
        )}
      </section>

      <section className="card form" data-tab="integraciones">
        <h3 className="set-h-first">{t("Importar desde qBittorrent")}</h3>
        <label className="inline"><input type="checkbox" checked={qimp.enabled} onChange={(e) => setQimp({ ...qimp, enabled: e.target.checked })} /> {t("Crear un trabajo por cada torrent que termine de descargarse en esta categoría")}</label>
        <p className="hint set-flush">
          {t("Cada minuto se consulta qBittorrent. El trabajo apunta a los archivos del torrent (qBittorrent debe verlos en la misma ruta que esta app, o añade una traducción en «Traducción de rutas») y")} <strong>{t("siempre espera tu revisión")}</strong>{t(". No se vuelve a importar el mismo torrent, y los que siembra esta app (marcados con el nombre del tracker) se ignoran.")}
        </p>
        <label>{t("Categoría de qBittorrent")}
          <input value={qimp.category} onChange={(e) => setQimp({ ...qimp, category: e.target.value })} placeholder={t("subir")} maxLength={60} spellCheck={false} />
          <span className="hint">{t("Distinta de la categoría en la que esta app siembra sus subidas. Requiere tener qBittorrent configurado arriba.")}</span>
        </label>
        <fieldset>
          <legend>{t("Trackers de estos trabajos (si no eliges, los marcados por defecto en General)")}</legend>
          {s.trackers.length === 0 ? <p className="muted small">{t("Añade primero algún tracker.")}</p> : (
            <div className="chips">
              {s.trackers.map((entry) => (
                <label key={entry.name} className={`chip ${qimp.trackers.includes(entry.name) ? "on" : ""}`}>
                  <input type="checkbox" checked={qimp.trackers.includes(entry.name)}
                         onChange={() => setQimp({ ...qimp, trackers: qimp.trackers.includes(entry.name) ? qimp.trackers.filter((x) => x !== entry.name) : [...qimp.trackers, entry.name] })} /> <TrackerIcon name={entry.name} />{entry.name}
                </label>
              ))}
            </div>
          )}
        </fieldset>
        <div className="row set-row-flush">
          <button type="button" className="ghost" disabled={!s.qbit_import_enabled} onClick={() => qimpAction("scan")}
                  title={s.qbit_import_enabled ? undefined : t("Guarda los ajustes con la importación activada primero")}>{t("Comprobar ahora")}</button>
          <button type="button" className="ghost" onClick={() => qimpAction("forget")}>{t("Olvidar lo ya importado")}</button>
          {qimpMsg && <span className={qimpMsg.ok ? "ok small" : "error small"} role="status">{qimpMsg.text}</span>}
        </div>
        {qimpStatus?.importing && (
          <p className="hint set-flush">
            {qimpStatus.error ? <span className="error">{t("Problema:")} {qimpStatus.error}</span>
              : <>{t("Activa. Última consulta:")} {qimpStatus.last_scan ? new Date(qimpStatus.last_scan).toLocaleTimeString("es") : t("aún no")} · {qimpStatus.waiting} sin terminar · {qimpStatus.created_total} trabajo(s) creados desde que arrancó.</>}
            {qimpStatus.skipped.length > 0 && <span className="muted small"> {t("No importables:")} {qimpStatus.skipped.join("; ")}</span>}
          </p>
        )}
      </section>

      <section className="card form" data-tab="automatizacion">
        <h3 className="set-h-first">{t("Radarr y Sonarr")}</h3>
        <p className="hint set-flush">
          {t("AutoUploadrr prepara el release; además avisa a Radarr (películas) o Sonarr (series) para que registren el archivo. Los añade sin vigilar y sin buscar, así que no descargan nada, y, según las opciones de cada programa, renombran el archivo o lo mueven a su biblioteca. Radarr y Sonarr deben ver las carpetas en la misma ruta que AutoUploadrr (si no, usa la traducción de rutas de más abajo).")}
        </p>
        <ArrSettings kind="radarr" saved={s.radarr} value={radarr} onChange={setRadarr} />
        <ArrSettings kind="sonarr" saved={s.sonarr} value={sonarr} onChange={setSonarr} />
        <label className="inline">
          <input type="checkbox" checked={arrAuto} onChange={(e) => setArrAuto(e.target.checked)} /> {t("Avisarles solos cuando empieza la subida (ya revisado)")}
        </label>
        <p className="hint set-flush">{t("Si lo dejas apagado, el botón «Añadir a Radarr/Sonarr» del detalle del trabajo lo hace cuando tú quieras.")}</p>
        <h4>{t("Juegos (RomM)")}</h4>
        <RommSettings saved={s.romm} value={romm} onChange={setRomm} />
      </section>

      <section className="card form" data-tab="automatizacion">
        <h3 className="set-h-first">{t("Traducción de rutas")}</h3>
        <label>{t("Una por línea:")} <code>{t("ruta del otro programa => ruta aquí")}</code>
          <textarea rows={3} value={pathMaps} spellCheck={false} onChange={(e) => setPathMaps(e.target.value)} placeholder={"/tv => /media/tv\n/movies => /media/movies"} />
          <span className="hint">{t("Solo si qBittorrent, Radarr o Sonarr ven tus medios en otra ruta (la de su contenedor). Debe acabar dentro de las carpetas de medios.")}</span>
        </label>
      </section>

      <section className="card form" data-tab="cola">
        <h3 className="set-h-first">{t("Cola")}</h3>
        <div className="grid2">
          <label>{t("Subidas a la vez (0 = sin límite)")}
            <input type="number" min={0} max={20} value={maxUp} onChange={(e) => setMaxUp(Math.min(20, Math.max(0, Number(e.target.value) || 0)))} />
          </label>
        </div>
        <p className="hint set-flush">
          {t("Además de los trabajos simultáneos del servidor (")}<code>AUR_WORKERS</code>{t("). Un trabajo que espera su turno sigue en cola y lo dice en su registro. Pausar la cola y cambiar la prioridad de un trabajo se hace desde el Panel y el detalle del trabajo.")}
        </p>
      </section>

      <section className="card form" data-tab="cola">
        <h3 className="set-h-first">{t("Reintentos con los trackers")}</h3>
        <div className="grid2">
          <label>{t("Reintentos")}
            <input type="number" min={0} max={5} value={retries} onChange={(e) => setRetries(Math.min(5, Math.max(0, Number(e.target.value) || 0)))} />
            <span className="hint">{t("Cuántas veces se repite una llamada al tracker que falla por un momento (sin conexión, 503, tiempo agotado). 0 = nunca.")}</span>
          </label>
          <label>{t("Espera inicial (segundos)")}
            <input type="number" min={1} max={120} value={retryDelay} onChange={(e) => setRetryDelay(Math.min(120, Math.max(1, Number(e.target.value) || 1)))} />
            <span className="hint">{t("Se duplica en cada reintento (con 15: 15 s, 30 s, 60 s…).")}</span>
          </label>
        </div>
        <p className="hint set-flush">
          {t("Una subida nunca se repite a ciegas: si el tracker pudo haberla recibido (tiempo agotado, error 500), primero se comprueba si el release ya está allí y, si no se puede comprobar, se da por fallida para que decidas tú con «Reintentar».")}
        </p>
      </section>

      <section className="card form" data-tab="mantenimiento">
        <h3 className="set-h-first">{t("Diagnóstico")}</h3>
        <Diagnostics />
      </section>

      <section className="card form" data-tab="mantenimiento">
        <h3 className="set-h-first">{t("Mantenimiento")}</h3>
        <label>{t("Borrar el historial de los trabajos terminados con más de (días)")}
          <input type="number" min={0} max={3650} value={retention} onChange={(e) => setRetention(Math.max(0, Number(e.target.value) || 0))} className="set-w160" />
          <span className="hint">{t("0 = no borrar nunca. Se revisa cada hora. Solo afecta a trabajos completados, fallidos o cancelados; nunca a los activos ni a los que esperan revisión, y jamás borra los vídeos (pueden estar sembrándose).")}</span>
        </label>
        <div className="row set-row-flush">
          <button type="button" className="ghost" disabled={retention < 1} onClick={cleanNow}>{t("Limpiar ahora")}</button>
          {cleanMsg && <span className={cleanMsg.ok ? "ok small" : "error small"} role="status">{cleanMsg.text}</span>}
        </div>
        <Leftovers />
      </section>

      <section className="card form" data-tab="mantenimiento">
        <h3 className="set-h-first">{t("Registro del servidor")}</h3>
        <ServerLog />
      </section>

      <section className="card form" data-tab="mantenimiento">
        <h3 className="set-h-first">{t("Clave secreta")}</h3>
        <RotateKey />
      </section>

      <section className="card form" data-tab="mantenimiento">
        <h3 className="set-h-first">{t("Copias de seguridad")}</h3>
        <label className="inline"><input type="checkbox" checked={backupOn} onChange={(e) => setBackupOn(e.target.checked)} /> {t("Copiar la base de datos una vez al día")}</label>
        <label>{t("Copias que se conservan")}
          <input type="number" min={1} max={60} value={backupKeep} onChange={(e) => setBackupKeep(Math.min(60, Math.max(1, Number(e.target.value) || 1)))} className="set-w160" />
        </label>
        <label className="inline"><input type="checkbox" checked={backupEncrypt} onChange={(e) => setBackupEncrypt(e.target.checked)} /> {t("Cifrar las copias con una contraseña")}</label>
        {backupEncrypt && (
          <label>{t("Contraseña de las copias")} {s.backup_passphrase_set && <span className="tag ok">{t("guardada")}</span>}
            <input type="password" value={backupPass} onChange={(e) => setBackupPass(e.target.value)} autoComplete="new-password" minLength={10} maxLength={200}
                   placeholder={s.backup_passphrase_set ? t("•••• (vacío para conservarla)") : t("mínimo 10 caracteres")} />
            <span className="hint">{t("Distinta de tu contraseña del panel.")} <strong>{t("Anótala fuera de aquí")}</strong>{t(": sin ella una copia cifrada no se puede abrir, y no hay forma de recuperarla.")}</span>
          </label>
        )}
        <Backups />
      </section>

      <div className="savebar">
        <span className="muted small">{t("Los cambios de todas las pestañas se guardan juntos.")}</span>
        <button disabled={busy}>{busy ? t("Guardando…") : "Guardar ajustes"}</button>
      </div>
    </form>
  );
}

/** "/tv => /media/tv" lines to the pairs the API takes; lines without the arrow are ignored. */
function parsePathMaps(text: string): { source: string; target: string }[] {
  return text.split("\n").map((line) => line.split("=>").map((p) => p.trim()))
    .filter((p) => p.length === 2 && p[0] && p[1]).map(([source, target]) => ({ source, target }));
}

function TemplateField({ value, onChange, placeholders, example }: { value: string; onChange: (v: string) => void; placeholders: Record<string, string>; example: string }) {
  return (
    <div className="field">
      <span className="label">{t("Plantilla (BBCode con marcadores)")}</span>
      <BBCodeEditor value={value} onChange={onChange} placeholders={placeholders} rows={9} placeholder={example} ariaLabel={t("Plantilla (BBCode con marcadores)")} />
      <span className="hint">{t("Pulsa un marcador para insertarlo donde tienes el cursor y pasa el ratón por encima para ver qué es. Los vacíos (sin tráiler, por ejemplo) no dejan huecos.")}</span>
    </div>
  );
}

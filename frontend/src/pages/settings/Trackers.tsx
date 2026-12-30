import { useState, type FormEvent } from "react";
import { api, type IdCheckRow, type SettingsView, type TrackerCheck, type TrackerDetail } from "../../api";
import BBCodeEditor from "../../BBCodeEditor";
import { SigField } from "./fields";
import { EMPTY_GAME, GameIds, gameToPayload, type GameForm } from "./GameIds";
import { IdTable, fromRows, toRows, type IdRow } from "./IdTable";
import { t } from "../../i18n";

// ---- trackers: list + full editor ----------------------------------------------------------------------

interface TrackerForm {
  name: string; isNew: boolean; base_url: string; api_key: string; announce_url: string;
  signature: string; anon_signature: string; pr_signature: string; anon_pr_signature: string;
  anon: boolean; personal_release: boolean; staff_flags: string[]; username: string; min_screenshots: string; source_tag: string;
  require_imdb: boolean; min_description_chars: string; max_name_length: string;
  banned_groups: string; name_pattern: string; scene_names: boolean; name_style: "dots" | "spaces"; description_template: string;
  name_template: string; name_template_disc: string; name_template_game: string; language_codes: string;
  screenshot_width: string; screenshot_links: boolean; require_direct_images: boolean; forbidden_file_chars: boolean; use_general_name: boolean;
  category_ids: IdRow[]; type_ids: IdRow[]; resolution_ids: IdRow[]; game: GameForm; games: boolean;
  api_key_set: boolean; announce_set: boolean;
}

const EMPTY_TRACKER: TrackerForm = {
  name: "", isNew: true, base_url: "", api_key: "", announce_url: "", signature: "", anon_signature: "",
  pr_signature: "", anon_pr_signature: "", anon: false, personal_release: false, staff_flags: [], username: "", min_screenshots: "0", source_tag: "",
  require_imdb: false, min_description_chars: "0", max_name_length: "0",
  banned_groups: "", name_pattern: "", scene_names: false, name_style: "dots", description_template: "",
  name_template: "", name_template_disc: "", name_template_game: "", language_codes: "",
  screenshot_width: "0", screenshot_links: true, require_direct_images: false, forbidden_file_chars: false, use_general_name: true,
  category_ids: toRows({ movie: 1, tv: 2 }),
  type_ids: toRows({ "Full Disc": 1, Remux: 2, Encode: 3, "WEB-DL": 4, WEBRip: 5, HDTV: 6 }),
  resolution_ids: toRows({ "4320p": 1, "2160p": 2, "1080p": 3, "1080i": 4, "720p": 5, "576p": 6, "576i": 7, "480p": 8, "480i": 9 }),
  game: EMPTY_GAME, games: false,
  api_key_set: false, announce_set: false,
};

function fromDetail(d: TrackerDetail): TrackerForm {
  return {
    name: d.name, isNew: false, base_url: d.base_url, api_key: "", announce_url: "", signature: d.signature,
    anon_signature: d.anon_signature, pr_signature: d.pr_signature, anon_pr_signature: d.anon_pr_signature,
    anon: d.anon, personal_release: d.personal_release, staff_flags: d.staff_flags ?? [], username: d.username, min_screenshots: String(d.min_screenshots),
    source_tag: d.source_tag ?? "", require_imdb: d.require_imdb, min_description_chars: String(d.min_description_chars),
    max_name_length: String(d.max_name_length), banned_groups: d.banned_groups.join(", "), name_pattern: d.name_pattern, scene_names: d.scene_names, name_style: d.name_style ?? "dots", description_template: d.description_template,
    name_template: d.name_template ?? "", name_template_disc: d.name_template_disc ?? "", name_template_game: d.name_template_game ?? "",
    language_codes: Object.entries(d.language_codes ?? {}).map(([k, v]) => `${k}=${v}`).join("\n"),
    screenshot_width: String(d.screenshot_width ?? 0), screenshot_links: d.screenshot_links ?? true,
    require_direct_images: d.require_direct_images ?? false, forbidden_file_chars: d.forbidden_file_chars ?? false, use_general_name: d.use_general_name ?? true,
    category_ids: toRows(d.category_ids), type_ids: toRows(d.type_ids), resolution_ids: toRows(d.resolution_ids),
    games: d.games, game: { cats: textIds(d.game_category_ids), types: textIds(d.game_type_ids), groups: { ...d.game_groups } }, api_key_set: d.api_key_set, announce_set: d.announce_set,
  };
}

const STAFF_FLAGS: [string, () => string][] = [
  ["internal", () => t("Interno")], ["featured", () => t("Destacado")], ["free", () => t("Descarga gratis")],
  ["doubleup", () => t("Subida doble")], ["refundable", () => t("Reembolsable")], ["sticky", () => t("Fijado arriba")],
];

const textIds = (o: Record<string, number>): Record<string, string> => Object.fromEntries(Object.entries(o).map(([k, v]) => [k, String(v)]));

export function Trackers({ s, onChange, onError }: { s: SettingsView; onChange: (v: SettingsView) => void; onError: (m: string) => void }) {
  const [f, setF] = useState<TrackerForm | null>(null);
  const [busy, setBusy] = useState(false);
  const [checking, setChecking] = useState<string | null>(null);
  const [checks, setChecks] = useState<Record<string, TrackerCheck>>({});
  const set = <K extends keyof TrackerForm>(k: K, v: TrackerForm[K]) => setF((cur) => (cur ? { ...cur, [k]: v } : cur));

  async function probe(name: string) {
    setChecking(name);
    try {
      const r = await api<TrackerCheck>(`/settings/trackers/${encodeURIComponent(name)}/check`, { method: "POST" });
      setChecks((c) => ({ ...c, [name]: r }));
      onError("");
    } catch (e) { onError((e as Error).message); }
    finally { setChecking(null); }
  }

  async function edit(name: string) {
    try { setF(fromDetail(await api<TrackerDetail>(`/settings/trackers/${encodeURIComponent(name)}`))); onError(""); }
    catch (e) { onError((e as Error).message); }
  }

  async function remove(name: string) {
    if (!confirm(t("¿Eliminar el tracker {name}?", { name }))) return;
    try {
      await api(`/settings/trackers/${encodeURIComponent(name)}`, { method: "DELETE" });
      onChange({ ...s, trackers: s.trackers.filter((entry) => entry.name !== name), default_trackers: s.default_trackers.filter((n) => n !== name) });
      if (f?.name === name) setF(null);
    } catch (e) { onError((e as Error).message); }
  }

  async function save(e: FormEvent) {
    e.preventDefault();
    if (!f) return;
    setBusy(true);
    try {
      const name = f.name.trim().toUpperCase();
      if (!name) throw new Error(t("Pon un nombre al tracker."));
      const body = {
        base_url: f.base_url.trim(), api_key: f.api_key.trim() || null, announce_url: f.announce_url.trim() || null,
        signature: f.signature, anon_signature: f.anon_signature, pr_signature: f.pr_signature,
        anon_pr_signature: f.anon_pr_signature, anon: f.anon, personal_release: f.personal_release, staff_flags: f.staff_flags, username: f.username.trim(),
        min_screenshots: Number(f.min_screenshots) || 0, source_tag: f.source_tag, require_imdb: f.require_imdb,
        min_description_chars: Number(f.min_description_chars) || 0, max_name_length: Number(f.max_name_length) || 0,
        banned_groups: f.banned_groups.split(/[,\n]/).map((g) => g.trim()).filter(Boolean), name_pattern: f.name_pattern.trim(), scene_names: f.scene_names, name_style: f.name_style, description_template: f.description_template,
        name_template: f.name_template.trim(), name_template_disc: f.name_template_disc.trim(), name_template_game: f.name_template_game.trim(),
        language_codes: Object.fromEntries(f.language_codes.split("\n").map((l) => l.split("=").map((x) => x.trim())).filter((p) => p[0] && p[1]).map((p) => [p[0], p[1]])),
        screenshot_width: Number(f.screenshot_width) || 0, screenshot_links: f.screenshot_links,
        require_direct_images: f.require_direct_images, forbidden_file_chars: f.forbidden_file_chars, use_general_name: f.use_general_name,
        category_ids: fromRows(t("categoría"), f.category_ids), type_ids: fromRows("tipo", f.type_ids),
        resolution_ids: fromRows(t("resolución"), f.resolution_ids), games: f.games, ...gameToPayload(f.game, s),
      };
      onChange(await api<SettingsView>(`/settings/trackers/${encodeURIComponent(name)}`, { method: "PUT", json: body }));
      setF(null);
    } catch (err) { onError((err as Error).message); }
    finally { setBusy(false); }
  }

  return (
    <section className="card">
      <div className="row set-row-mb">
        <h3>{t("Trackers")}</h3><span className="spacer" />
        <button type="button" className="ghost" onClick={() => setF({ ...EMPTY_TRACKER })}>{t("+ Añadir tracker")}</button>
      </div>
      {s.trackers.length === 0 ? <p className="muted">{t("Ninguno configurado.")}</p> : (
        <div className="table-wrap"><table>
          <thead><tr><th>{t("Nombre")}</th><th>{t("URL")}</th><th>{t("API key")}</th><th>{t("Announce")}</th><th>{t("Anónimo")}</th><th>{t("Capturas mín.")}</th><th><span className="sr-only">{t("Acciones")}</span></th></tr></thead>
          <tbody>{s.trackers.map((entry) => (
            <tr key={entry.name}>
              <td>{entry.name}{s.default_trackers.includes(entry.name) && <span className="tag">{t("por defecto")}</span>}</td>
              <td className="small">{entry.base_url}</td>
              <td>{entry.api_key_set ? "✔" : "✘"}</td><td>{entry.announce_set ? "✔" : "✘"}</td>
              <td>{entry.anon ? t("sí") : "—"}</td><td>{entry.min_screenshots || "—"}</td>
              <td className="set-nowrap">
                <button type="button" className="ghost" disabled={checking === entry.name} onClick={() => probe(entry.name)}>
                  {checking === entry.name ? t("Probando…") : "Probar"}</button>{" "}
                <button type="button" className="ghost" onClick={() => edit(entry.name)}>{t("Editar")}</button>{" "}
                <button type="button" className="ghost danger" onClick={() => remove(entry.name)}>{t("Eliminar")}</button>
              </td>
            </tr>))}
          </tbody>
        </table></div>
      )}

      {Object.entries(checks).filter(([name]) => s.trackers.some((entry) => entry.name === name)).map(([name, r]) => (
        <div key={name} className={`notice ${r.ok ? "ok" : "warn"} set-notice-mt`}>
          <strong>{name}</strong>: {r.message}{r.latency_ms != null && <span className="muted small"> ({r.latency_ms} ms)</span>}
          {r.ids && (["category", "type", "resolution"] as const).map((g) => {
            const bad = r.ids![g].filter((row: IdCheckRow) => row.status === "mismatch");
            const unknown = r.ids![g].filter((row: IdCheckRow) => row.status === "unknown");
            return (bad.length > 0 || unknown.length > 0) && (
              <div key={g} className="small">
                {g === "category" ? t("Categoría") : g === "type" ? t("Tipo") : t("Resolución")}:{" "}
                {bad.map((row) => t("{key} (id {id}) es «{found}» en el tracker", { key: row.key, id: row.id, found: row.found })).join("; ")}
                {bad.length > 0 && unknown.length > 0 && "; "}
                {unknown.length > 0 && <span className="muted">{t("sin confirmar:")} {unknown.map((row) => row.key).join(", ")}</span>}
              </div>);
          })}
        </div>))}

      {f && (
        <form className="form trackerform" onSubmit={save}>
          <h4>{f.isNew ? "Nuevo tracker (UNIT3D)" : `Editar ${f.name}`}</h4>
          <div className="grid2">
            <label>{t("Nombre")}<input value={f.name} disabled={!f.isNew} onChange={(e) => set("name", e.target.value)} required /></label>
            <label>{t("URL base")}<input value={f.base_url} onChange={(e) => set("base_url", e.target.value)} placeholder="https://tracker.example" required /></label>
            <label>{t("API key")} {f.api_key_set && <span className="tag ok">{t("guardada")}</span>}
              <input type="password" value={f.api_key} autoComplete="off" onChange={(e) => set("api_key", e.target.value)} placeholder={f.api_key_set ? t("•••• (vacío para conservarla)") : ""} /></label>
            <label>{t("Announce URL (con passkey)")} {f.announce_set && <span className="tag ok">{t("guardada")}</span>}
              <input type="password" value={f.announce_url} autoComplete="off" onChange={(e) => set("announce_url", e.target.value)} placeholder={f.announce_set ? t("•••• (vacío para conservarla)") : ""} /></label>
            <label>{t("Tu usuario en el tracker")}<input value={f.username} onChange={(e) => set("username", e.target.value)} placeholder={t("opcional")} autoComplete="off" />
              <span className="hint">{t("Con él, el menú Trackers lista también lo que subiste por tu cuenta.")}</span></label>
            <label>{t("Etiqueta «source» del torrent")}<input value={f.source_tag} onChange={(e) => set("source_tag", e.target.value)} placeholder={t("opcional")} />
              <span className="hint">{t("Hace único el hash del torrent en este tracker.")}</span></label>
          </div>
          <fieldset>
            <legend>{t("Reglas del tracker (se avisa en la revisión si un release las incumple)")}</legend>
            <div className="grid2">
              <label>{t("Capturas mínimas (0 = ninguna)")}<input type="number" min={0} max={12} value={f.min_screenshots} onChange={(e) => set("min_screenshots", e.target.value)} /></label>
              <label>{t("Descripción mínima, en caracteres (0 = ninguna)")}<input type="number" min={0} max={20000} value={f.min_description_chars} onChange={(e) => set("min_description_chars", e.target.value)} /></label>
              <label>{t("Longitud máxima del nombre (0 = ninguna)")}<input type="number" min={0} max={500} value={f.max_name_length} onChange={(e) => set("max_name_length", e.target.value)} /></label>
            </div>
            <label className="inline"><input type="checkbox" checked={f.require_imdb} onChange={(e) => set("require_imdb", e.target.checked)} /> {t("Exige un ID de IMDb")}</label>
            <label>{t("Cómo se envía el nombre")}
              <select value={f.name_style} onChange={(e) => set("name_style", e.target.value as "dots" | "spaces")}>
                <option value="dots">{t("Con puntos: Paper.Birds.2010.1080p.WEB-DL.DDP2.0.H.264")}</option>
                <option value="spaces">{t("Con espacios: Paper Birds 2010 1080p WEB-DL DDP2.0 H.264")}</option>
              </select>
              <span className="hint">{t("Solo cambia lo que recibe este tracker; los puntos de un valor (2.0, 5.1, H.264) se conservan. Las reglas de abajo se comprueban con el nombre ya cambiado.")}</span>
            </label>
            <label className="inline"><input type="checkbox" checked={f.scene_names} onChange={(e) => set("scene_names", e.target.checked)} /> {t("Nombres estilo scene: sin espacios ni símbolos (solo letras, números, puntos, guiones)")}</label>
            <label>{t("Grupos prohibidos (separados por comas)")}
              <input value={f.banned_groups} onChange={(e) => set("banned_groups", e.target.value)} placeholder={t("YIFY, RARBG")} spellCheck={false} />
              <span className="hint">{t("El grupo es lo que va tras el último guion del nombre. Se compara sin distinguir mayúsculas.")}</span>
            </label>
            <label>{t("Formato obligatorio del nombre (expresión regular, opcional)")}
              <input value={f.name_pattern} onChange={(e) => set("name_pattern", e.target.value)} placeholder={t("^[A-Z].*-[A-Za-z0-9]+$")} spellCheck={false} />
              <span className="hint">{t("Si el nombre no la cumple, se avisa en la revisión.")}</span>
            </label>
          </fieldset>
          <fieldset>
            <legend>{t("Nombre por plantilla y capturas")}</legend>
            <p className="hint">{t("Si una plantilla está rellena, el nombre de ese tipo de release se escribe con ella (ignora «Cómo se envía el nombre» y el estilo scene); vacía, se envía el nombre de siempre. Los huecos vacíos no dejan espacios dobles ni corchetes sueltos.")}</p>
            <label className="inline"><input type="checkbox" checked={f.use_general_name} onChange={(e) => set("use_general_name", e.target.checked)} /> {t("Usar la plantilla general en las que estén vacías (Ajustes → General)")}</label>
            <label>{t("Plantilla: Encode, WEB-DL, WEBRip y HDTV")}<input value={f.name_template} onChange={(e) => set("name_template", e.target.value)} spellCheck={false} /></label>
            <label>{t("Plantilla: disco completo y Remux")}<input value={f.name_template_disc} onChange={(e) => set("name_template_disc", e.target.value)} spellCheck={false} /></label>
            <label>{t("Plantilla: juegos")}<input value={f.name_template_game} onChange={(e) => set("name_template_game", e.target.value)} spellCheck={false} /></label>
            <span className="hint">{t("Datos disponibles:")} {Object.entries(s.name_placeholders).map(([k, v]) => `{${k}} ${v}`).join(" · ")}</span>
            <label>{t("Códigos de idioma propios (uno por línea: idioma=CÓDIGO)")}
              <textarea rows={3} value={f.language_codes} onChange={(e) => set("language_codes", e.target.value)} placeholder={"es-419=LAT\nen=ING"} spellCheck={false} />
              <span className="hint">{t("Para los idiomas que este tracker escribe distinto del habitual (ESP, LAT, CAT, EUS, GAL, ING, FRA, ALE, ITA, POR, JAP, COR, CHI, RUS).")}</span>
            </label>
            <div className="grid2">
              <label>{t("Ancho de las capturas, [img=N] (0 = el general)")}<input type="number" min={0} max={1200} value={f.screenshot_width} onChange={(e) => set("screenshot_width", e.target.value)} /></label>
            </div>
            <label className="inline"><input type="checkbox" checked={f.screenshot_links} onChange={(e) => set("screenshot_links", e.target.checked)} /> {t("Cada captura enlaza a la imagen completa (desmarcado: solo la imagen)")}</label>
            <label className="inline"><input type="checkbox" checked={f.require_direct_images} onChange={(e) => set("require_direct_images", e.target.checked)} /> {t("Avisar si el enlace de una captura es la página del visor y no la imagen")}</label>
            <label className="inline"><input type="checkbox" checked={f.forbidden_file_chars} onChange={(e) => set("forbidden_file_chars", e.target.checked)} /> {t("Avisar de ficheros o carpetas con caracteres prohibidos")}</label>
          </fieldset>
          <div className="field">
            <span className="label">{t("Plantilla de la descripción de este tracker (vacía = la general)")}</span>
            <BBCodeEditor value={f.description_template} onChange={(v) => set("description_template", v)} placeholders={s.description_placeholders} rows={6}
                          placeholder={"[center]{poster}[/center]\n{overview}\n{screenshots}"} ariaLabel={t("Plantilla de la descripción de este tracker (vacía = la general)")} />
          </div>
          <label className="inline"><input type="checkbox" checked={f.anon} onChange={(e) => set("anon", e.target.checked)} /> {t("Subir siempre de forma anónima a este tracker")}</label>
          <label className="inline"><input type="checkbox" checked={f.personal_release} onChange={(e) => set("personal_release", e.target.checked)} /> {t("Marcar como release personal (usa las firmas de release personal)")}</label>
          <fieldset className="field">
            <legend className="label">{t("Opciones de staff (solo si tu cuenta puede usarlas; el resto se envía desactivado)")}</legend>
            {STAFF_FLAGS.map(([flag, label]) => (
              <label className="inline" key={flag}>
                <input type="checkbox" checked={f.staff_flags.includes(flag)}
                       onChange={(e) => set("staff_flags", e.target.checked ? [...f.staff_flags, flag] : f.staff_flags.filter((x) => x !== flag))} /> {label()}
              </label>
            ))}
          </fieldset>
          <div className="grid2">
            <SigField label={t("Firma")} value={f.signature} onChange={(v) => set("signature", v)} />
            <SigField label={t("Firma anónima")} value={f.anon_signature} onChange={(v) => set("anon_signature", v)} />
            <SigField label={t("Firma de release personal")} value={f.pr_signature} onChange={(v) => set("pr_signature", v)} />
            <SigField label={t("Firma anónima de release personal")} value={f.anon_pr_signature} onChange={(v) => set("anon_pr_signature", v)} />
          </div>
          <p className="hint set-flush">{t("Si activaste las firmas globales arriba, estas quedan guardadas pero no se usan.")}</p>
          <details>
            <summary>{t("Ids del tracker (avanzado)")}</summary>
            <p className="hint">{t("Los ids de categoría, tipo y resolución cambian de un sitio UNIT3D a otro. Los de fábrica valen para la mayoría; corrige aquí los que no coincidan.")}</p>
            <IdTable label={t("Categorías")} rows={f.category_ids} onChange={(r) => set("category_ids", r)} />
            <IdTable label={t("Tipos (fuente)")} rows={f.type_ids} onChange={(r) => set("type_ids", r)} />
            <IdTable label={t("Resoluciones")} rows={f.resolution_ids} onChange={(r) => set("resolution_ids", r)} />
          </details>
          <label className="inline"><input type="checkbox" checked={f.games} onChange={(e) => set("games", e.target.checked)} /> {t("Este tracker admite juegos")}</label>
          {f.games && <GameIds s={s} value={f.game} onChange={(g) => set("game", g)} />}
          <div className="row set-row-flush">
            <button disabled={busy}>{busy ? t("Guardando…") : "Guardar tracker"}</button>
            <button type="button" className="ghost" onClick={() => setF(null)}>{t("Cancelar")}</button>
          </div>
        </form>
      )}
    </section>
  );
}

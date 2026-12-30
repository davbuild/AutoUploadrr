import { useState } from "react";
import { api, type SettingsView } from "../../api";
import { t } from "../../i18n";

export type ArrKind = "radarr" | "sonarr";
export interface ArrForm { on: boolean; url: string; key: string; profile: number; rename: boolean; root: string; move: boolean; tag: string; group: string }
interface Probe { app: string; version: string; profiles: { id: number; name: string }[]; root_folders: string[]; folders_visible: Record<string, boolean>; naming_enabled: boolean }

/** The form state for one program, from what is stored. */
export function arrForm(saved: SettingsView["radarr"], kind: ArrKind): ArrForm {
  return {
    on: Boolean(saved), url: saved?.url ?? (kind === "radarr" ? "http://radarr:7878" : "http://sonarr:8989"), key: "",
    profile: saved?.quality_profile_id ?? 0, rename: saved?.rename_before_upload ?? false,
    root: saved?.root_folder ?? "", move: saved?.move_to_library ?? false, tag: saved?.tag ?? "autouploadrr", group: saved?.release_group ?? "AutoUploadrr",
  };
}

/** What goes into the settings request for one program: its fields, or the flag that removes it. */
export function arrPayload(kind: ArrKind, f: ArrForm): Record<string, unknown> {
  return f.on
    ? { [kind]: { url: f.url.trim(), api_key: f.key || null, quality_profile_id: f.profile, rename_before_upload: f.rename, root_folder: f.root.trim(), move_to_library: f.rename && f.move, tag: f.tag.trim(), release_group: f.group.trim() } }
    : { [`clear_${kind}`]: true };
}

/** Radarr / Sonarr: address, key and the quality profile they insist on when a title is added. They are only told about titles whose files are already there. */
export function ArrSettings({ kind, saved, value, onChange }: { kind: ArrKind; saved: SettingsView["radarr"]; value: ArrForm; onChange: (v: ArrForm) => void }) {
  const [profiles, setProfiles] = useState<Probe["profiles"] | null>(null);
  const [folders, setFolders] = useState<string[]>([]);
  const [probe, setProbe] = useState<Probe | null>(null);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{ ok: boolean; text: string } | null>(null);
  const name = kind === "radarr" ? "Radarr" : "Sonarr";

  async function test() {
    setBusy(true);
    setResult(null);
    try {
      const found = await api<Probe>(`/arr/${kind}/test`, { method: "POST", json: { url: value.url.trim(), api_key: value.key || null } });
      setProfiles(found.profiles);
      setFolders(found.root_folders);
      setProbe(found);
      setResult({ ok: true, text: t("{app} {version} responde.", { app: found.app, version: found.version }) });
      const next = { ...value };
      if (!found.profiles.some((p) => p.id === value.profile)) next.profile = found.profiles[0]?.id ?? 0;
      if (!value.root && found.root_folders.length > 0) next.root = found.root_folders[0];
      onChange(next);
    } catch (e) {
      setResult({ ok: false, text: (e as Error).message });
    } finally {
      setBusy(false);
    }
  }

  const shown = profiles ?? (value.profile ? [{ id: value.profile, name: `#${value.profile}` }] : []);
  return (
    <div className="arrbox">
      <label className="inline">
        <input type="checkbox" checked={value.on} onChange={(e) => onChange({ ...value, on: e.target.checked })} />{" "}
        {kind === "radarr" ? t("Avisar a Radarr de las películas preparadas") : t("Avisar a Sonarr de las series preparadas")}
      </label>
      {value.on && (
        <>
          <div className="grid2">
            <label>{t("Dirección")}
              <input value={value.url} onChange={(e) => onChange({ ...value, url: e.target.value })} placeholder={kind === "radarr" ? "http://192.168.1.10:7878" : "http://192.168.1.10:8989"} spellCheck={false} />
            </label>
            <label>{t("Clave de API")} {saved?.api_key_set && <span className="tag ok">{t("guardada")}</span>}
              <input type="password" value={value.key} onChange={(e) => onChange({ ...value, key: e.target.value })} autoComplete="new-password"
                     placeholder={saved?.api_key_set ? t("•••• (vacío para conservarla)") : ""} />
            </label>
          </div>
          <div className="row">
            <label className="set-field-grow">{t("Perfil de calidad (lo exige {name} al añadir un título)", { name })}
              <select value={value.profile} onChange={(e) => onChange({ ...value, profile: Number(e.target.value) })} disabled={shown.length === 0}>
                {shown.length === 0 && <option value={0}>{t("Pulsa «Probar» para ver los perfiles")}</option>}
                {shown.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
              </select>
            </label>
            <button type="button" className="ghost" disabled={busy} onClick={() => void test()}>{busy ? t("Comprobando…") : t("Probar y cargar perfiles")}</button>
          </div>
          <label>{t("Etiqueta para los títulos que añade AutoUploadrr (vacío = ninguna)")}
            <input value={value.tag} onChange={(e) => onChange({ ...value, tag: e.target.value })} placeholder="autouploadrr" spellCheck={false} maxLength={50} />
          </label>
          <label>{t("Grupo de lanzamiento que verá {name} en los archivos de AutoUploadrr (vacío = el que detecte)", { name })}
            <input value={value.group} onChange={(e) => onChange({ ...value, group: e.target.value })} placeholder="AutoUploadrr" spellCheck={false} maxLength={50} />
          </label>
          <label className="inline">
            <input type="checkbox" checked={value.rename} onChange={(e) => onChange({ ...value, rename: e.target.checked })} />{" "}
            {t("Que {name} renombre los archivos antes de subir", { name })}
          </label>
          {value.rename && <p className="hint set-flush">{t("Se hace antes de preparar el release: {name} renombra el archivo con su formato y el release se prepara con el nombre nuevo. Si no puede, no se sube nada y el trabajo falla con el motivo. Cambia nombres de archivos de verdad; los trabajos de prueba (dry-run) no se tocan. Tiene que estar activado «Renombrar» en los ajustes de {name}.", { name })}</p>}
          {value.rename && (
            <div className="nested">
              <label className="inline">
                <input type="checkbox" checked={value.move} onChange={(e) => onChange({ ...value, move: e.target.checked })} />{" "}
                {t("Mover el archivo a la biblioteca de {name}", { name })}
              </label>
              {value.move && (
                <>
                  <label>{t("Carpeta de la biblioteca")}
                    <input list={`${kind}-roots`} value={value.root} onChange={(e) => onChange({ ...value, root: e.target.value })}
                           placeholder={kind === "radarr" ? "/media/movies" : "/media/tv"} spellCheck={false} />
                    <datalist id={`${kind}-roots`}>{folders.map((f) => <option key={f} value={f} />)}</datalist>
                  </label>
                  <p className="hint set-flush">{t("En vez de renombrarlo donde está, {name} lo importa (mueve) a esta carpeta, con su carpeta y nombre; el release se prepara y se siembra desde ahí. Solo archivos sueltos (una carpeta o pack se renombra donde está) y si la biblioteca ya tiene un archivo de ese título, falla sin sobrescribir. La ruta debe ser la misma para AutoUploadrr y para {name}, o estar traducida en «Traducción de rutas».", { name })}</p>
                </>
              )}
            </div>
          )}
          {probe && !probe.naming_enabled && <p className="error small set-flush" role="status">{t("{name} tiene desactivado «Renombrar» (Ajustes → Gestión de medios): actívalo o no renombrará nada.", { name })}</p>}
          {probe && value.root && probe.folders_visible[value.root] === false && <p className="error small set-flush" role="status">{t("AutoUploadrr no ve la carpeta {path} en esa ruta: móntala igual en los dos contenedores o tradúcela en «Traducción de rutas».", { path: value.root })}</p>}
          {result && <p className={result.ok ? "ok small set-flush" : "error small set-flush"} role="status">{result.text}</p>}
        </>
      )}
    </div>
  );
}

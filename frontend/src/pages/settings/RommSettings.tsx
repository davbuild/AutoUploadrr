import { useState } from "react";
import { api, type SettingsView } from "../../api";
import { t } from "../../i18n";

export type UploadMode = "auto" | "game" | "platform";
export interface RommForm { on: boolean; url: string; token: string; library: string; mode: UploadMode; auto: boolean; move: boolean }
interface Probe { platforms: number; roms: number; library_visible: boolean }

/** The form state for RomM, from what is stored. */
export function rommForm(saved: SettingsView["romm"]): RommForm {
  return { on: Boolean(saved), url: saved?.url ?? "http://romm:8080", token: "", library: saved?.library_path ?? "", mode: saved?.upload_mode ?? "auto", auto: saved?.auto_add ?? true, move: saved?.move_to_library ?? false };
}

/** What goes into the settings request: RomM's fields, or the flag that removes it. */
export function rommPayload(f: RommForm): Record<string, unknown> {
  return f.on
    ? { romm: { url: f.url.trim(), token: f.token || null, library_path: f.library.trim(), upload_mode: f.mode, auto_add: f.auto, move_to_library: f.auto && f.move } }
    : { clear_romm: true };
}

/** RomM: address, client token, where its library is for AutoUploadrr, and how the games are uploaded. */
export function RommSettings({ saved, value, onChange }: { saved: SettingsView["romm"]; value: RommForm; onChange: (v: RommForm) => void }) {
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{ ok: boolean; text: string } | null>(null);
  const [probe, setProbe] = useState<Probe | null>(null);

  async function test() {
    setBusy(true);
    setResult(null);
    try {
      const found = await api<Probe>("/romm/test", { method: "POST", json: { url: value.url.trim(), token: value.token || null, library_path: value.library.trim() } });
      setProbe(found);
      setResult({ ok: true, text: t("RomM responde: {platforms} plataformas, {roms} juegos.", { platforms: found.platforms, roms: found.roms }) });
    } catch (e) {
      setProbe(null);
      setResult({ ok: false, text: (e as Error).message });
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="arrbox">
      <label className="inline">
        <input type="checkbox" checked={value.on} onChange={(e) => onChange({ ...value, on: e.target.checked })} /> {t("Usar la biblioteca de juegos de RomM")}
      </label>
      {value.on && (
        <>
          <div className="grid2">
            <label>{t("Dirección")}
              <input value={value.url} onChange={(e) => onChange({ ...value, url: e.target.value })} placeholder="http://192.168.1.10:8080" spellCheck={false} />
            </label>
            <label>{t("Token de cliente")} {saved?.token_set && <span className="tag ok">{t("guardado")}</span>}
              <input type="password" value={value.token} onChange={(e) => onChange({ ...value, token: e.target.value })} autoComplete="new-password"
                     placeholder={saved?.token_set ? t("•••• (vacío para conservarlo)") : "rmm_…"} />
            </label>
          </div>
          <label>{t("Carpeta de la biblioteca de RomM (la que contiene «roms»), como la ve AutoUploadrr")}
            <input value={value.library} onChange={(e) => onChange({ ...value, library: e.target.value })} placeholder="/media/romm/library" spellCheck={false} />
          </label>
          <label>{t("Subir los juegos como")}
            <select value={value.mode} onChange={(e) => onChange({ ...value, mode: e.target.value as UploadMode })}>
              <option value="auto">{t("Automático (un torrent por sistema en arcade y cartuchos; uno por juego en el resto)")}</option>
              <option value="game">{t("Un torrent por juego")}</option>
              <option value="platform">{t("Un torrent por sistema (su carpeta entera)")}</option>
            </select>
          </label>
          <label className="inline">
            <input type="checkbox" checked={value.auto} onChange={(e) => onChange({ ...value, auto: e.target.checked })} /> {t("Añadir los juegos a RomM solos cuando empieza la subida")}
          </label>
          <p className="hint set-flush">{t("Enlaza el archivo en «roms» de esa biblioteca y le pide un escaneo; AutoUploadrr necesita permiso de escritura en esa carpeta. El original se queda donde está y sigue sembrando.")}</p>
          {value.auto && (
            <label className="inline">
              <input type="checkbox" checked={value.move} onChange={(e) => onChange({ ...value, move: e.target.checked })} /> {t("Mover el archivo a la biblioteca de RomM (se borra de su carpeta y se siembra desde allí)")}
            </label>
          )}
          <p className="hint set-flush">{t("El token se crea en RomM (Ajustes → Tokens de cliente) con los permisos de lectura de ROMs y plataformas. Solo se lee la biblioteca: no se cambia nada en RomM.")}</p>
          <div className="row">
            <button type="button" className="ghost" disabled={busy} onClick={() => void test()}>{busy ? t("Comprobando…") : t("Probar")}</button>
          </div>
          {probe && !probe.library_visible && value.library.trim() !== "" && <p className="error small set-flush" role="status">{t("AutoUploadrr no ve la carpeta «roms» dentro de {path}: móntala en los dos contenedores en la misma ruta.", { path: value.library.trim() })}</p>}
          {result && <p className={result.ok ? "ok small set-flush" : "error small set-flush"} role="status">{result.text}</p>}
        </>
      )}
    </div>
  );
}

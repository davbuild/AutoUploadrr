import { useCallback, useEffect, useState, type FormEvent, type ReactNode } from "react";
import { api, type ImportResult, type SettingsView } from "../api";
import { ErrorNote, Skeleton } from "../components";
import { useToast } from "../toast";
import { GeneralForm } from "./settings/GeneralForm";
import { Trackers } from "./settings/Trackers";
import { t } from "../i18n";
import "../styles/settings.css";

/** The sections, grouped by what they are about: the sidebar shows the group names, the phone's strip just runs them in order. */
const SETTINGS_GROUPS: { group: string; tabs: [string, string][] }[] = [
  { group: "Básico", tabs: [["general", "General"], ["trackers", "Trackers"]] },
  { group: "Contenido", tabs: [["cola", "Cola y espacio"], ["integraciones", "Imágenes y torrents"]] },
  { group: "Sistema", tabs: [["automatizacion", "Automatización"], ["avisos", "Avisos"], ["mantenimiento", "Mantenimiento y diagnóstico"]] },
];
const SETTINGS_TABS = SETTINGS_GROUPS.flatMap((g) => g.tabs);
const TAB_KEY = "aur.settingsTab";

function initialTab(): string {
  try {
    const saved = localStorage.getItem(TAB_KEY) ?? "";
    return SETTINGS_TABS.some(([id]) => id === saved) ? saved : "general";
  } catch { return "general"; }
}

export default function Settings() {
  const [tab, setTab] = useState(initialTab);
  const toast = useToast();
  const pick = (id: string) => { setTab(id); try { localStorage.setItem(TAB_KEY, id); } catch { /* storage blocked */ } };
  const [s, setS] = useState<SettingsView | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<ReactNode>(null);

  const load = useCallback(() => {
    api<SettingsView>("/settings").then(setS).catch((e) => setError((e as Error).message));
  }, []);
  useEffect(load, [load]);

  if (!s) return <>{error ? <ErrorNote error={error} /> : <Skeleton lines={6} />}</>;

  return (
    <>
      <h2>{t("Ajustes")}</h2>
      <div className="settings-layout">
        <nav className="tabs" role="tablist" aria-label={t("Secciones de los ajustes")}>
          {SETTINGS_GROUPS.map((g) => (
            <div key={g.group} className="tabgroup" role="presentation">
              <span className="tabgroup-name" aria-hidden="true">{t(g.group)}</span>
              {g.tabs.map(([id, label]) => (
                <button key={id} type="button" role="tab" aria-selected={tab === id} className={tab === id ? "on" : ""} onClick={() => pick(id)}>{t(label)}</button>
              ))}
            </div>
          ))}
        </nav>
        <div className="settings-body">
          <ErrorNote error={error} />
          {notice && <div className="notice" role="status">{notice}</div>}
          {tab === "trackers" && (
            <>
              <Trackers s={s} onError={setError} onChange={(v) => { setS(v); setError(null); toast.ok("Tracker guardado."); }} />
              <ImportCard onError={setError} onDone={(r) => { setNotice(<ImportSummary r={r} />); setError(null); load(); }} />
            </>
          )}
          <GeneralForm key={JSON.stringify(s)} s={s} tab={tab} onError={setError}
                       onSaved={(v) => { setS(v); setError(null); toast.ok("Ajustes guardados."); }} />
        </div>
      </div>
    </>
  );
}

function ImportSummary({ r }: { r: ImportResult }) {
  const skipped = Object.entries(r.skipped);
  return (
    <div>
      <strong>{t("Importación terminada.")}</strong>{" "}
      Trackers: {r.imported_trackers.join(", ") || "ninguno"}.
      {r.applied.length > 0 && <> {t("Opciones aplicadas:")} {r.applied.join(", ")}.</>}
      {skipped.length > 0 && (
        <details><summary className="small">{t("Omitidos (")}{skipped.length})</summary>
          <ul className="small">{skipped.map(([k, why]) => <li key={k}><strong>{k}</strong>: {why}</li>)}</ul></details>
      )}
      {r.ignored.length > 0 && (
        <details><summary className="small">{t("Opciones de tu config que esta app no usa (")}{r.ignored.length})</summary>
          <p className="small muted">{t("Son de Upload Assistant y aquí no tienen efecto:")} {r.ignored.join(", ")}.</p></details>
      )}
    </div>
  );
}

function ImportCard({ onDone, onError }: { onDone: (r: ImportResult) => void; onError: (m: string) => void }) {
  const [text, setText] = useState("");
  async function load(file: File | undefined) {
    if (!file) return;
    if (file.size > 2_000_000) return onError(t("El archivo es demasiado grande (máximo 2 MB)."));
    setText(await file.text());                      // shown in the box so it can be read before importing
  }
  async function submit(e: FormEvent) {
    e.preventDefault();
    try {
      const r = await api<ImportResult>("/settings/import", { method: "POST", json: { content: text } });
      setText("");
      onDone(r);
    } catch (err) {
      onError((err as Error).message);
    }
  }
  return (
    <details className="card">
      <summary>{t("Importar config.py de Uploadrr")}</summary>
      <form className="form" onSubmit={submit}>
        <p className="hint">{t("Sube tu archivo")} <code>config.py</code>{t(" o pega su contenido abajo. Se lee como datos, nunca se ejecuta. Solo se importan los trackers con clave y passkey reales; las claves se guardan cifradas y no se vuelven a mostrar. Lo que importes se puede seguir editando abajo.")}</p>
        <label>{t("Subir el archivo")}
          <input type="file" accept=".py,.txt,text/x-python,text/plain" onChange={(e) => { void load(e.target.files?.[0]); e.target.value = ""; }} />
        </label>
        <textarea rows={8} aria-label={t("Contenido de config.py")} value={text} onChange={(e) => setText(e.target.value)} placeholder="config = { … }" spellCheck={false} />
        <button disabled={!text.trim()}>{t("Importar")}</button>
      </form>
    </details>
  );
}

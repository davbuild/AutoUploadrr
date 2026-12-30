import { useEffect, useMemo, useState } from "react";
import { api } from "./api";
import { BBCode } from "./bbcode";
import BBCodeEditor from "./BBCodeEditor";
import { ErrorNote } from "./components";
import { t } from "./i18n";
import "./styles/panels.css";

interface Preview {
  name: string;
  base: string;       // the shared text
  generated: string;
  trackers: { name: string; bbcode: string; signature: string; base: string; custom: boolean }[];
}

interface Props {
  jobId: number;
  releaseName: string;
  /** Names of the job's trackers, so drafts can be sent for all of them. */
  trackers: string[];
  /** Text written for every tracker; null means "use what the server has" (generated, or already saved). */
  value: string | null;
  onValue: (v: string | null) => void;
  /** Text written for one tracker only. A tracker without an entry uses the shared text. */
  overrides: Record<string, string>;
  onOverrides: (o: Record<string, string>) => void;
  editable: boolean;
}

const LIMIT = 20_000;

/** The map the server expects: text for trackers with their own, null for the rest (clears a saved one). */
export const draftMap = (trackers: string[], overrides: Record<string, string>): Record<string, string | null> =>
  Object.fromEntries(trackers.map((entry) => [entry, overrides[entry] ?? null]));

export default function DescriptionPanel({ jobId, releaseName, trackers, value, onValue, overrides, onOverrides, editable }: Props) {
  const [data, setData] = useState<Preview | null>(null);
  const [tracker, setTracker] = useState("");
  const [rendered, setRendered] = useState(false);
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const overridesKey = useMemo(() => JSON.stringify(overrides), [overrides]);

  // Ask the server after a short pause, so signatures and the base text match what will be sent.
  useEffect(() => {
    const timer = setTimeout(() => {
      const json: Record<string, unknown> = { name: releaseName, description: value };
      if (editable) json.descriptions = draftMap(trackers, overrides);   // read-only view shows what was saved
      api<Preview>(`/jobs/${jobId}/preview`, { method: "POST", json })
        .then((d) => {
          setData(d);
          setError(null);
          setTracker((cur) => (d.trackers.some((entry) => entry.name === cur) ? cur : d.trackers[0]?.name ?? ""));
        })
        .catch((e) => setError((e as Error).message));
    }, 350);
    return () => clearTimeout(timer);
    // overridesKey stands for the overrides object, which changes identity on every keystroke elsewhere
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [jobId, releaseName, value, overridesKey, editable, trackers.join("|")]);

  const current = data?.trackers.find((entry) => entry.name === tracker);
  const custom = editable && tracker in overrides;
  const shared = value ?? data?.base ?? "";
  const text = custom ? overrides[tracker] : shared;
  const signature = current?.signature ?? "";
  // Same join the server uses, computed locally so what you see is what you copy while typing.
  const finalText = editable ? [text.trim(), signature.trim()].filter(Boolean).join("\n\n") : current?.bbcode ?? "";

  const edit = (next: string) => (custom ? onOverrides({ ...overrides, [tracker]: next }) : onValue(next));
  const toggleCustom = (on: boolean) => {
    if (on) onOverrides({ ...overrides, [tracker]: shared });
    else onOverrides(Object.fromEntries(Object.entries(overrides).filter(([entry]) => entry !== tracker)));
  };

  async function copy() {
    try {
      await navigator.clipboard.writeText(finalText); // needs https or localhost
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      setError(t("No se pudo copiar automáticamente: selecciona el texto y usa Ctrl+C."));
    }
  }

  return (
    <div className="descpanel">
      <div className="desc-toolbar">
        {data && data.trackers.length > 1 && (
          <select value={tracker} onChange={(e) => setTracker(e.target.value)} aria-label={t("Tracker")} className="pnl-w-auto">
            {data.trackers.map((entry) => (
              <option key={entry.name} value={entry.name}>{entry.name}{(editable ? entry.name in overrides : entry.custom) ? " ✎" : ""}</option>
            ))}
          </select>
        )}
        <span className="spacer" />
        <label className="inline small">
          <input type="checkbox" checked={rendered} onChange={(e) => setRendered(e.target.checked)} /> {t("Ver renderizado")}
        </label>
        <button type="button" className="ghost" disabled={!current} onClick={copy}>{copied ? "Copiado" : "Copiar BBCode"}</button>
      </div>

      <ErrorNote error={error} />

      {editable && data && data.trackers.length > 1 && current && (
        <label className="inline small">
          <input type="checkbox" checked={custom} onChange={(e) => toggleCustom(e.target.checked)} />
          {t("Usar una descripción distinta solo para")} {current.name} <span className="muted">{t("(✎ = tiene la suya)")}</span>
        </label>
      )}

      {!data ? (
        <p className="muted small">{t("Generando…")}</p>
      ) : rendered ? (
        <div className="preview-box">
          {finalText.trim() ? <BBCode text={finalText} /> : <p className="muted small">{t("La descripción está vacía.")}</p>}
        </div>
      ) : editable ? (
        <>
          <BBCodeEditor className="bb-editor" preview={false} rows={12} value={text} maxLength={LIMIT} onChange={edit}
                        ariaLabel={custom ? t("Descripción en BBCode solo para {tracker}", { tracker }) : t("Descripción en BBCode")} />
          <div className="row pnl-m0">
            <button type="button" className="ghost" onClick={() => edit(data.generated)}>{t("Restaurar la generada")}</button>
            <span className="spacer" />
            <span className="hint">{text.length.toLocaleString("es")} / {LIMIT.toLocaleString("es")}</span>
          </div>
          {signature.trim() && (
            <div className="sigblock">
              <span className="hint">{t("Firma de")} {tracker}: se añade al final y se cambia en Ajustes</span>
              <pre>{signature}</pre>
            </div>
          )}
        </>
      ) : (
        <pre className="mediainfo bb-raw" tabIndex={0}>{finalText || t("La descripción está vacía.")}</pre>
      )}
    </div>
  );
}

import { useRef, useState, type KeyboardEvent } from "react";
import { BBCode } from "./bbcode";
import { SHORTCUT, TOOLS, replaceRange, sampleFill, type Edit } from "./bbcodeEdit";
import { t } from "./i18n";
import "./styles/panels.css";

interface Props {
  value: string;
  onChange: (v: string) => void;
  ariaLabel: string;
  rows?: number;
  maxLength?: number;
  placeholder?: string;
  className?: string;
  /** Template markers ({title}…) with what each means: they get a button each, and the preview fills them with examples. */
  placeholders?: Record<string, string>;
  /** The "Vista previa" switch; off where the page has its own way to see the rendered text. */
  preview?: boolean;
}

/** A BBCode text box with formatting buttons, one-click markers and a preview, so nobody has to remember the tags. */
export default function BBCodeEditor({ value, onChange, ariaLabel, rows = 8, maxLength, placeholder, className, placeholders, preview: canPreview = true }: Props) {
  const box = useRef<HTMLTextAreaElement>(null);
  const [preview, setPreview] = useState(false);

  function apply(make: (v: string, s: number, e: number) => Edit) {
    const el = box.current;
    const start = el?.selectionStart ?? value.length;
    const end = el?.selectionEnd ?? value.length;
    const next = make(value, start, end);
    onChange(next.value);
    requestAnimationFrame(() => {                       // after React wrote the new text, put the cursor where the edit says
      el?.focus();
      el?.setSelectionRange(next.start, next.end);
    });
  }

  function onKey(e: KeyboardEvent<HTMLTextAreaElement>) {
    const tool = (e.ctrlKey || e.metaKey) && !e.altKey ? TOOLS.find((x) => x.id === SHORTCUT[e.key.toLowerCase()]) : undefined;
    if (tool) {
      e.preventDefault();
      apply(tool.apply);
    }
  }

  return (
    <div className="bbed">
      <div className="bb-tools" role="toolbar" aria-label={t("Formato")}>
        {TOOLS.map((tool) => (
          <button key={tool.id} type="button" className={`ghost bb-tool bb-tool-${tool.id}`} title={t(tool.title)} aria-label={t(tool.title)} onClick={() => apply(tool.apply)}>
            {tool.id.length === 1 ? tool.label : t(tool.label)}
          </button>
        ))}
        <span className="spacer" />
        {canPreview && (
          <label className="inline small">
            <input type="checkbox" checked={preview} onChange={(e) => setPreview(e.target.checked)} /> {t("Vista previa")}
          </label>
        )}
      </div>

      {placeholders && (
        <div className="bb-markers">
          <span className="hint">{t("Insertar un marcador:")}</span>
          {Object.entries(placeholders).map(([name, what]) => (
            <button key={name} type="button" className="ghost bb-marker" title={t(what)} onClick={() => apply((v, s, e) => replaceRange(v, s, e, `{${name}}`))}>
              <code>{`{${name}}`}</code>
            </button>
          ))}
        </div>
      )}

      {canPreview && preview ? (
        <div className="preview-box">
          {value.trim() ? <BBCode text={placeholders ? sampleFill(value) : value} /> : <p className="muted small">{t("La descripción está vacía.")}</p>}
          {placeholders && <p className="hint pnl-mb0">{t("Los marcadores se muestran con datos de ejemplo.")}</p>}
        </div>
      ) : (
        <textarea ref={box} className={className} rows={rows} value={value} maxLength={maxLength} onChange={(e) => onChange(e.target.value)} onKeyDown={onKey}
                  spellCheck={false} placeholder={placeholder} aria-label={ariaLabel} />
      )}
    </div>
  );
}

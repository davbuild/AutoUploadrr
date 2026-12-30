import { t } from "../../i18n";

export interface IdRow { key: string; id: string }

export const toRows = (ids: Record<string, number>): IdRow[] => Object.entries(ids).map(([key, id]) => ({ key, id: String(id) }));

/** The rows as a name -> id object. Rows left completely empty are ignored; a name without a number, a number that is not whole
 *  or a repeated name is an error that says which table it is in. */
export function fromRows(label: string, rows: IdRow[]): Record<string, number> {
  const out: Record<string, number> = {};
  for (const { key, id } of rows) {
    const name = key.trim();
    if (!name && !id.trim()) continue;
    if (!name || !/^\d+$/.test(id.trim())) throw new Error(t("Los ids de {label} deben tener un nombre y un número entero (revisa «{name}»).", { label, name: name || "…" }));
    if (name in out) throw new Error(t("Los ids de {label} repiten el nombre «{name}».", { label, name }));
    out[name] = Number(id);
  }
  return out;
}

/** A table of `name → id` rows that can be edited, added to and removed from. */
export function IdTable({ label, rows, onChange, keyPlaceholder }: { label: string; rows: IdRow[]; onChange: (r: IdRow[]) => void; keyPlaceholder?: string }) {
  const edit = (i: number, patch: Partial<IdRow>) => onChange(rows.map((r, n) => (n === i ? { ...r, ...patch } : r)));
  return (
    <div className="field">
      <span className="label">{label}</span>
      {rows.map((r, i) => (
        <div className="row" key={i}>
          <input value={r.key} onChange={(e) => edit(i, { key: e.target.value })} placeholder={keyPlaceholder ?? t("nombre")} aria-label={`${label}: ${t("nombre")}`} spellCheck={false} />
          <input value={r.id} inputMode="numeric" onChange={(e) => edit(i, { id: e.target.value })} placeholder="id" aria-label={`${label}: id`} className="pnl-w-auto" />
          <button type="button" className="ghost danger" aria-label={t("Quitar")} onClick={() => onChange(rows.filter((_, n) => n !== i))}>✕</button>
        </div>
      ))}
      <button type="button" className="ghost" onClick={() => onChange([...rows, { key: "", id: "" }])}>{t("+ Añadir fila")}</button>
    </div>
  );
}

import type { GamePreset, SettingsView } from "../../api";
import { t } from "../../i18n";

/** The game ids of one tracker, as text so a half-typed number is not lost: category id by group, type id by platform and the
 *  group each platform is filed under when this tracker differs from the usual. */
export interface GameForm { cats: Record<string, string>; types: Record<string, string>; groups: Record<string, string> }

export const EMPTY_GAME: GameForm = { cats: {}, types: {}, groups: {} };

const text = (o: Record<string, number>): Record<string, string> => Object.fromEntries(Object.entries(o).map(([k, v]) => [k, String(v)]));
export const gameFromIds = (p: GamePreset): GameForm => ({ cats: text(p.game_category_ids), types: text(p.game_type_ids), groups: { ...p.game_groups } });

function ids(label: string, values: Record<string, string>): Record<string, number> {
  const out: Record<string, number> = {};
  for (const [key, v] of Object.entries(values)) {
    if (!v.trim()) continue;
    if (!/^\d+$/.test(v.trim())) throw new Error(t("Los ids de {label} deben ser números enteros (revisa «{name}»).", { label, name: key }));
    out[key] = Number(v);
  }
  return out;
}

export function gameToPayload(g: GameForm, s: SettingsView): GamePreset {
  const usual = Object.fromEntries(s.game_platforms.map((p) => [p.key, p.default_group]));
  return {
    game_category_ids: ids(t("categorías de juegos"), g.cats), game_type_ids: ids(t("tipos de juegos"), g.types),
    game_groups: Object.fromEntries(Object.entries(g.groups).filter(([k, grp]) => grp && grp !== usual[k])),   // only what differs from the usual
  };
}

export function GameIds({ s, value, onChange }: { s: SettingsView; value: GameForm; onChange: (g: GameForm) => void }) {
  const groups = Object.entries(s.game_group_labels);
  const setCat = (k: string, v: string) => onChange({ ...value, cats: { ...value.cats, [k]: v } });
  const setType = (k: string, v: string) => onChange({ ...value, types: { ...value.types, [k]: v } });
  const setGroup = (k: string, v: string) => onChange({ ...value, groups: { ...value.groups, [k]: v } });
  return (
    <details>
      <summary>{t("Juegos: categorías y tipos")}</summary>
      <p className="hint">{t("La categoría de un juego depende de su grupo (arcade/retro, consolas, PC) y el tipo, de su plataforma. Una casilla vacía significa que este tracker no tiene ese id; un juego sin id de grupo usa «General».")}</p>
      <div className="row">
        <button type="button" className="ghost" onClick={() => onChange(gameFromIds(s.game_preset))}>{t("Rellenar con los ids de NOBS")}</button>
        <button type="button" className="ghost danger" onClick={() => onChange(EMPTY_GAME)}>{t("Vaciar")}</button>
      </div>
      <fieldset>
        <legend>{t("Id de categoría por grupo")}</legend>
        <div className="grid2">
          <label>{t("General (si el grupo no tiene id)")}<input value={value.cats.game ?? ""} inputMode="numeric" onChange={(e) => setCat("game", e.target.value)} /></label>
          {groups.map(([g, label]) => (
            <label key={g}>{label}<input value={value.cats[g] ?? ""} inputMode="numeric" onChange={(e) => setCat(g, e.target.value)} /></label>
          ))}
        </div>
      </fieldset>
      <fieldset>
        <legend>{t("Tipo y grupo por plataforma")}</legend>
        <label>{t("Tipo general (si la plataforma no tiene id)")}<input value={value.types.Game ?? ""} inputMode="numeric" onChange={(e) => setType("Game", e.target.value)} /></label>
        <div className="table-wrap"><table>
          <thead><tr><th>{t("Plataforma")}</th><th>{t("Grupo")}</th><th>{t("Id de tipo")}</th></tr></thead>
          <tbody>{s.game_platforms.map((p) => (
            <tr key={p.key}>
              <td>{p.name} <span className="muted small">{p.key}</span></td>
              <td>
                <select value={value.groups[p.key] || p.default_group} onChange={(e) => setGroup(p.key, e.target.value)} aria-label={`${p.name}: ${t("Grupo")}`}>
                  {groups.map(([g, label]) => <option key={g} value={g}>{label}</option>)}
                </select>
              </td>
              <td><input value={value.types[p.key] ?? ""} inputMode="numeric" onChange={(e) => setType(p.key, e.target.value)} aria-label={`${p.name}: ${t("Id de tipo")}`} className="pnl-w-auto" /></td>
            </tr>))}
          </tbody>
        </table></div>
      </fieldset>
    </details>
  );
}

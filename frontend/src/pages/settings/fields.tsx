import { t } from "../../i18n";
// Small form pieces shared by the settings sections.

export function SigField({ label, value, onChange }: { label: string; value: string; onChange: (v: string) => void }) {
  return (
    <label>{label}
      <textarea rows={4} value={value} maxLength={5000} spellCheck={false} onChange={(e) => onChange(e.target.value)} placeholder={t("BBCode")} />
    </label>
  );
}

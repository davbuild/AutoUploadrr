import { t } from "./i18n";
/** Spanish names for the internal stage and level keys that the log stores. Unknown keys pass through unchanged. */
const STAGES: Record<string, string> = {
  queued: "cola",
  metadata: "metadatos",
  prepare: "preparación",
  screenshots: "capturas",
  review: "revisión",
  publish: "subida",
  duplicates: "duplicados",
  torrent: "torrent",
  upload: "subida",
  seed: "siembra",
  arr: "Radarr/Sonarr",
  retry: "reintento",
};

const LEVELS: Record<string, string> = { info: "INFO", warn: "AVISO", error: "ERROR" };

export const stageLabel = (stage: string): string => STAGES[stage] ? t(STAGES[stage]) : stage;
export const levelLabel = (level: string): string => LEVELS[level] ? t(LEVELS[level]) : level.toUpperCase();

import { useState } from "react";

/** The tracker's own icon, next to its name. A tracker without one (or one that cannot be reached) shows nothing. */
export function TrackerIcon({ name }: { name: string }) {
  const [broken, setBroken] = useState(false);
  if (broken) return null;
  return <img className="tracker-icon" src={`/api/trackers/${encodeURIComponent(name)}/icon`} alt="" width={16} height={16} loading="lazy" onError={() => setBroken(true)} />;
}

/** A list of tracker names, each with its icon. */
export function TrackerNames({ names }: { names: string[] }) {
  return (
    <>
      {names.map((n, i) => <span key={n} className="tracker-name"><TrackerIcon name={n} />{n}{i < names.length - 1 ? ", " : ""}</span>)}
    </>
  );
}

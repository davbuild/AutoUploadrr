import { useEffect, useRef, useState, type DragEvent, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { ApiError, api, uploadFile, whenPaced, type Job, type SeriesMode } from "../api";
import { ErrorNote } from "../components";
import { t } from "../i18n";
import PreCheck from "../PreCheck";
import TmdbPicker, { type TmdbChoice } from "../TmdbPicker";
import { MAX_BATCH, addSource, fmtSize, isGameName, isMediaName, parseSources } from "../sources";
import { TrackerIcon } from "../TrackerIcon";
import "../styles/jobs.css";

interface Outcome { source: string; id?: number; error?: string }
interface Sending { id: number; name: string; size: number; fraction: number; error?: string; done?: boolean }

export default function NewJob() {
  const nav = useNavigate();
  const [text, setText] = useState("");
  const [available, setAvailable] = useState<string[]>([]);
  const [selected, setSelected] = useState<string[]>([]);
  const [withGames, setWithGames] = useState<string[]>([]);   // the trackers that take games
  const [anonymous, setAnonymous] = useState(false);
  const [dryRun, setDryRun] = useState(false);
  const [review, setReview] = useState(true);
  const [seriesMode, setSeriesMode] = useState<SeriesMode>("auto");
  const [tmdbChoice, setTmdbChoice] = useState<TmdbChoice | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [outcomes, setOutcomes] = useState<Outcome[]>([]);
  const [sending, setSending] = useState<Sending[]>([]);
  const [over, setOver] = useState(false);
  const picker = useRef<HTMLInputElement>(null);
  const abort = useRef<AbortController | null>(null);
  const counter = useRef(0);

  useEffect(() => () => abort.current?.abort(), []);   // leaving the page cancels what is still being sent

  const patch = (id: number, change: Partial<Sending>) => setSending((all) => all.map((s) => (s.id === id ? { ...s, ...change } : s)));

  async function send(files: File[]) {
    const controller = (abort.current = new AbortController());
    const entries = files.map((f) => ({ file: f, id: ++counter.current }));
    setSending((all) => [...all, ...entries.map(({ file, id }) => ({ id, name: file.name, size: file.size, fraction: 0, error: isMediaName(file.name) ? undefined : t("No es un vídeo ni un juego") }))]);
    for (const { file, id } of entries) {
      if (!isMediaName(file.name) || controller.signal.aborted) continue;
      try {
        let saved: Awaited<ReturnType<typeof uploadFile>>;
        for (let attempt = 0; ; attempt++) {
          try {
            saved = await uploadFile(file, (fraction) => patch(id, { fraction }), controller.signal);
            break;
          } catch (err) {                                    // the server paces uploads: wait the time it asks for, then retry this file
            if (!(err instanceof ApiError && err.status === 429) || attempt >= 5) throw err;
            const wait = Number(/(\d+) s/.exec(err.message)?.[1] ?? 10);
            await new Promise<void>((resolve) => {
              const timer = setTimeout(resolve, (wait + 1) * 1000);
              controller.signal.addEventListener("abort", () => { clearTimeout(timer); resolve(); }, { once: true });
            });
            if (controller.signal.aborted) return;
          }
        }
        patch(id, { fraction: 1, done: true });
        setText((current) => addSource(current, saved.path));
      } catch (e) {
        if (e instanceof DOMException) return;
        patch(id, { error: (e as Error).message });
      }
    }
  }

  const drop = (e: DragEvent) => { e.preventDefault(); setOver(false); if (e.dataTransfer.files.length) void send([...e.dataTransfer.files]); };

  useEffect(() => {
    Promise.all([api<string[]>("/trackers"), api<string[]>("/trackers/default"), api<string[]>("/trackers/games")])
      .then(([all, preselected, games]) => { setAvailable(all); setSelected(preselected); setWithGames(games); })
      .catch((e) => setError((e as Error).message));
  }, []);

  const toggle = (name: string) =>
    setSelected((s) => (s.includes(name) ? s.filter((x) => x !== name) : [...s, name]));

  const parsed = parseSources(text);
  const gamesOnly = parsed.sources.length > 0 && parsed.sources.every((x) => isGameName(x));   // every line is a game: only trackers that take games make sense
  useEffect(() => {
    if (gamesOnly) setSelected((s) => s.filter((x) => withGames.includes(x)));
  }, [gamesOnly, withGames]);

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (parsed.tooMany) {
      setError(t("Máximo {n} trabajos de una vez.", { n: MAX_BATCH }));
      return;
    }
    setBusy(true);
    setError(null);
    const results: Outcome[] = [];
    for (const source of parsed.sources) {
      const create = (allowDuplicate: boolean) => whenPaced(() => api<Job>("/jobs", { method: "POST", json: { source, trackers: selected, anonymous, dry_run: dryRun, review, series_mode: seriesMode, ...(allowDuplicate ? { allow_duplicate: true } : {}), ...(tmdbChoice && parsed.sources.length === 1 ? { tmdb: { tmdb_id: tmdbChoice.tmdb_id, kind: tmdbChoice.kind } } : {}) } }));
      try {
        let job: Job;
        try {
          job = await create(false);
        } catch (err) {
          if (!(err instanceof ApiError && err.status === 409) || !confirm(t("{msg}. ¿Crearlo igualmente?", { msg: err.message }))) throw err;
          job = await create(true);
        }
        for (const id of job.children ?? [job.id]) results.push({ source, id });
      } catch (err) {
        results.push({ source, error: (err as Error).message });
      }
    }
    setBusy(false);
    const failed = results.filter((r) => r.error);
    if (failed.length === 0 && results.length === 1) {
      nav(`/jobs/${results[0].id}`);
      return;
    }
    setOutcomes(results);
    setText(failed.map((r) => r.source).join("\n")); // keep only what still needs fixing
  }

  const created = outcomes.filter((o) => o.id !== undefined);
  const failed = outcomes.filter((o) => o.error);
  const count = parsed.sources.length;

  return (
    <>
      <h2>{t("Nuevo job")}</h2>
      <form className="card form" onSubmit={submit}>
        <label>{t("Rutas de archivos del servidor (una por línea)")}
          <textarea rows={count > 1 ? 8 : 3} value={text} onChange={(e) => setText(e.target.value)} required spellCheck={false}
                    placeholder={"/media/movies/Movie.2020.1080p.WEB-DL-GROUP.mkv"} />
          <span className="hint">
            {t("Cada línea crea un trabajo con las mismas opciones. Las líneas vacías y las que empiezan por # se ignoran. Las rutas solo se aceptan dentro de las carpetas de medios permitidas del servidor.")}
            {parsed.duplicates > 0 && ` ${t("Se ha quitado {n} línea(s) repetida(s).", { n: parsed.duplicates })}`}
          </span>
        </label>

        <div className={`dropzone ${over ? "over" : ""}`} onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)} onDrop={drop}>
          <span>{t("Arrastra aquí vídeos o juegos de tu equipo para subirlos al servidor")}</span>
          <button type="button" className="ghost" onClick={() => picker.current?.click()}>{t("Elegir archivos…")}</button>
          <input ref={picker} type="file" multiple hidden accept="video/*,.mkv,.m2ts,.ts,.vob,.zip,.7z,.iso,.cue,.bin,.img,.chd,.gba,.gb,.gbc,.nes,.sfc,.smc,.n64,.z64,.v64,.gen,.smd,.sms,.gg,.pce,.nds,.3ds,.cia,.nsp,.xci,.nsz,.xcz,.rvz,.gcz,.wbfs,.cso"
                 onChange={(e) => { if (e.target.files?.length) void send([...e.target.files]); e.target.value = ""; }} />
          {sending.length > 0 && (
            <ul className="sendlist" aria-live="polite">
              {sending.map((s) => (
                <li key={s.id} className={s.error ? "bad" : s.done ? "ok" : ""}>
                  <span className="wrap">{s.name} <span className="muted small">({fmtSize(s.size)})</span></span>
                  {s.error ? <span className="small">{s.error}</span>
                    : s.done ? <span className="small">{t("Subido y añadido a la lista")}</span>
                    : <span className="bar" role="progressbar" aria-valuenow={Math.round(s.fraction * 100)} aria-valuemin={0} aria-valuemax={100}><div style={{ width: `${s.fraction * 100}%` }} /></span>}
                </li>
              ))}
            </ul>
          )}
          <span className="hint">{t("Se guardan en la carpeta de subidas (uploads) y la ruta se añade sola a la lista de arriba. Vídeos y juegos (ROMs, imágenes de disco o un zip con ellas).")}</span>
        </div>

        <fieldset>
          <legend>{t("Trackers de destino")}</legend>
          {available.length === 0 && <p className="muted small">{t("No hay trackers configurados. Añádelos en Ajustes.")}</p>}
          <div className="chips">
            {available.map((name) => (
              <label key={name} className={`chip ${selected.includes(name) ? "on" : ""}`}
                     title={gamesOnly && !withGames.includes(name) ? t("Este tracker no admite juegos (Ajustes → Trackers → Editar)") : undefined}>
                <input type="checkbox" checked={selected.includes(name)} disabled={gamesOnly && !withGames.includes(name)} onChange={() => toggle(name)} /> <TrackerIcon name={name} />{name}
                {gamesOnly && !withGames.includes(name) && <span className="tag">{t("sin juegos")}</span>}
              </label>
            ))}
          </div>
        </fieldset>


        <PreCheck trackers={selected} />

        {count === 1 && <TmdbPicker value={tmdbChoice} onChange={setTmdbChoice} />}

        <label className="inline">{t("Si es una carpeta con varios archivos (serie, películas o juegos), subir como")}{" "}
          <select value={seriesMode} onChange={(e) => setSeriesMode(e.target.value as SeriesMode)}>
            <option value="auto">{t("Automático (un pack por temporada; varias películas o juegos, un pack)")}</option>
            <option value="pack">{t("Pack completo (un solo torrent)")}</option>
            <option value="seasons">{t("Por temporada")}</option>
            <option value="episodes">{t("Episodios sueltos")}</option>
            <option value="separate">{t("Cada película o juego por separado (un torrent cada uno)")}</option>
          </select>
          <span className="hint">{t("Una carpeta con varias películas o juegos sube como un pack con título y descripción propios, o como un trabajo por título. En los dos casos cada película va a su carpeta en Radarr y cada juego a la de su plataforma en RomM.")}</span>
        </label>
        <label className="inline"><input type="checkbox" checked={review} onChange={(e) => setReview(e.target.checked)} /> {t("Pedir revisión antes de subir")}</label>
        <label className="inline"><input type="checkbox" checked={anonymous} onChange={(e) => setAnonymous(e.target.checked)} /> {t("Subida anónima")}</label>
        <label className="inline"><input type="checkbox" checked={dryRun} onChange={(e) => setDryRun(e.target.checked)} /> {t("Prueba (dry-run): prepara todo, no sube nada")}</label>

        <ErrorNote error={error} />
        <button disabled={busy || selected.length === 0 || count === 0}>
          {busy ? t("Creando…") : count > 1 ? t("Crear {n} trabajos", { n: count }) : t("Crear job")}
        </button>
      </form>

      {outcomes.length > 0 && (
        <section className="card" aria-live="polite">
          <h3 className="job-heading-first">{t("Resultado")}</h3>
          {created.length > 0 && (
            <p className="ok">
              {t("{n} trabajo(s) creado(s):", { n: created.length })} {created.map((o, i) => (
                <span key={o.id}>{i > 0 && ", "}<Link to={`/jobs/${o.id}`}>#{o.id}</Link></span>
              ))}. <Link to="/">{t("Ir al panel")}</Link>
            </p>
          )}
          {failed.length > 0 && (
            <>
              <p className="error">{t("{n} línea(s) no se pudieron crear; siguen en la lista de arriba para corregirlas:", { n: failed.length })}</p>
              <ul className="results">
                {failed.map((o) => <li key={o.source} className="bad"><code className="wrap">{o.source}</code> — {o.error}</li>)}
              </ul>
            </>
          )}
        </section>
      )}
    </>
  );
}

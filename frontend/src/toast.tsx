import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { addToast, lifetime, removeToast, type Toast, type ToastKind } from "./toasts";
import { t } from "./i18n";

interface Api { ok: (text: string) => void; error: (text: string) => void }

const Ctx = createContext<Api | null>(null);

/** Short messages that fade by themselves, for results nobody needs to keep on the page ("Ajustes guardados."). */
export function ToastProvider({ children }: { children: ReactNode }) {
  const [list, setList] = useState<Toast[]>([]);
  const next = useRef(0);
  const timers = useRef(new Map<number, ReturnType<typeof setTimeout>>());

  const dismiss = useCallback((id: number) => {
    clearTimeout(timers.current.get(id));
    timers.current.delete(id);
    setList((l) => removeToast(l, id));
  }, []);

  const show = useCallback((kind: ToastKind, text: string) => {
    const toast = { id: ++next.current, kind, text };
    setList((l) => addToast(l, toast));
    timers.current.set(toast.id, setTimeout(() => dismiss(toast.id), lifetime(toast)));
  }, [dismiss]);

  useEffect(() => () => timers.current.forEach(clearTimeout), []);

  const api = useMemo<Api>(() => ({ ok: (entry) => show("ok", entry), error: (entry) => show("error", entry) }), [show]);

  return (
    <Ctx.Provider value={api}>
      {children}
      <div className="toasts" aria-live="polite" aria-atomic="false">
        {list.map((entry) => (
          <div key={entry.id} className={`toast ${entry.kind}`} role={entry.kind === "error" ? "alert" : "status"}>
            <span>{entry.text}</span>
            <button type="button" className="ghost" aria-label={t("Cerrar el aviso")} onClick={() => dismiss(entry.id)}>✕</button>
          </div>
        ))}
      </div>
    </Ctx.Provider>
  );
}

export function useToast(): Api {
  const v = useContext(Ctx);
  if (!v) throw new Error("useToast outside ToastProvider");
  return v;
}

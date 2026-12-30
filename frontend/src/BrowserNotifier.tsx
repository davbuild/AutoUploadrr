import { useEffect, useRef } from "react";
import { useNavigate } from "react-router-dom";
import { apiList, type Job } from "./api";
import { jobTitle } from "./components";
import { EVENT_TEXT, detectChanges, loadPrefs, pendingReview, snapshot } from "./notifier";
import { showPending } from "./pageTitle";
import { t } from "./i18n";

const POLL_MS = 15_000;

/** Renders nothing. While the panel is open it keeps the tab title's review counter up to date and, if the user allowed
 *  it, shows a desktop notification when a job reaches review, completes or fails and the panel is not in front. */
export default function BrowserNotifier() {
  const navigate = useNavigate();
  const navigateRef = useRef(navigate);
  navigateRef.current = navigate;

  useEffect(() => {
    let previous: Map<number, string> | null = null;
    let stopped = false;

    async function poll() {
      try {
        const { items } = await apiList<Job>("/jobs?limit=50");
        if (stopped) return;
        showPending(pendingReview(items));
        const prefs = loadPrefs();
        const canShow = prefs.enabled && typeof Notification !== "undefined" && Notification.permission === "granted";
        const away = document.visibilityState !== "visible" || !document.hasFocus();
        if (canShow && away) {
          for (const { id, event } of detectChanges(previous, items, prefs)) {
            const job = items.find((j) => j.id === id)!;
            const n = new Notification(`${t(EVENT_TEXT[event])} · #${id}`, { body: jobTitle(job), tag: `aur-${id}-${event}` });
            n.onclick = () => { window.focus(); navigateRef.current(`/jobs/${id}`); n.close(); };
          }
        }
        previous = snapshot(items);
      } catch {
        /* offline or logged out: the next round tries again */
      }
    }

    poll();
    const timer = setInterval(poll, POLL_MS);
    return () => { stopped = true; clearInterval(timer); showPending(0); };
  }, []);

  return null;
}

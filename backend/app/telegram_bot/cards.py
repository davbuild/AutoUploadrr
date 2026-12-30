"""The text and buttons the bot shows for a job: review and status cards."""

from __future__ import annotations

from fastapi import FastAPI

from app import jobs as jobs_db
from app import notify
from app.api import review as review_api
from app.notify import Rows
from app.orm import Job, JobStatus
from app.settings_store import load_settings
from app.telegram_bot.model import (
    STATUS_TEXT,
    _chunks,
    _e,
    _mark,
    job_title,
)


class CardsMixin:
    def __init__(self, app: FastAPI) -> None:
        self.app = app
        self._waiting: dict[str, int] = {}                     # chat -> job whose TMDb id was asked for
    def _meta_options(self, job_id: int, code: str) -> tuple[str, list[str]]:
        job = jobs_db.get_job(job_id)
        configs = [cfg for name in (job.trackers if job else []) if (cfg := load_settings().effective_tracker(name))]
        if code in ("st", "vt"):
            return "release_type", sorted({k for cfg in configs for k in cfg.type_ids})
        if code in ("ss", "vs"):
            return "source", list(review_api.SOURCE_CHOICES)
        return "resolution", sorted({k for cfg in configs for k in cfg.resolution_ids})

    # -- cards -----------------------------------------------------------------------------

    async def render(self, job_id: int, view: str = "c") -> tuple[str, Rows]:
        """The text and buttons for a job in its current state. `view` is the last button code (confirmations and menus)."""
        job = jobs_db.get_job(job_id)
        if job is None:
            return "Ese trabajo ya no existe.", [[("📋 Trabajos", "jb:0:l")]]
        status = job.status
        if view == "ca" and not JobStatus(status).finished:
            return (f"❌ ¿Cancelar el trabajo #{job_id}?\n{_e(job_title(job))}",
                    [[("Sí, cancelar", f"jb:{job_id}:cay"), ("Volver", f"jb:{job_id}:c")]])
        if status == JobStatus.AWAITING_REVIEW.value:
            return self._review_card(job, view)
        return self._status_card(job)

    def _review_card(self, job: Job, view: str) -> tuple[str, Rows]:
        jid = job.id
        release = job.release or {}
        meta = release.get("meta") or {}
        trackers = ", ".join(job.trackers)
        if view == "ap":
            return (f"✅ ¿Subir #{jid} a {_e(trackers)}?\n<code>{_e(release.get('name', ''))}</code>"
                    + ("\n<i>Prueba (dry-run): no se subirá nada.</i>" if job.dry_run else ""),
                    [[("Sí, subir", f"jb:{jid}:apy"), ("Volver", f"jb:{jid}:c")]])
        menus = {"vt": ("🎞 Tipo", "st"), "vs": ("📀 Fuente", "ss"), "vr": ("📺 Resolución", "sr")}
        if view in menus:
            label, setter = menus[view]
            options = self._meta_options(jid, view)[1]
            current = {"vt": meta.get("release_type"), "vs": meta.get("source"), "vr": meta.get("resolution")}[view]
            rows = _chunks([(_mark(o == current, o), f"jb:{jid}:{setter}:{i}") for i, o in enumerate(options)], 3)
            return f"{label} de #{jid}\nActual: <b>{_e(current or 'sin definir')}</b>", rows + [[("⬅️ Volver", f"jb:{jid}:c")]]
        lines = [f"🔎 <b>Listo para revisar</b> · #{jid}", _e(job_title(job)), f"<code>{_e(release.get('name', ''))}</code>",
                 f"Trackers: {_e(trackers)}" + (" · anónimo" if job.anonymous else "") + (" · <i>dry-run</i>" if job.dry_run else ""),
                 f"Tipo: {_e(meta.get('release_type') or '—')} · Fuente: {_e(meta.get('source') or '—')} · "
                 f"Resolución: {_e(meta.get('resolution') or '—')}",
                 f"Capturas: {len(release.get('screenshot_urls') or [])}"]
        if not meta.get("tmdb_id"):
            lines.append("⚠️ Sin coincidencia en TMDb: usa «Cambiar TMDb».")
        link = load_settings().telegram.link_base_url
        if link:
            lines.append(f'<a href="{_e(link)}/jobs/{jid}">Abrir en el panel</a> (descripción, capturas, duplicados)')
        return "\n".join(lines), notify.review_rows(jid)

    def _status_card(self, job: Job) -> tuple[str, Rows]:
        jid = job.id
        d = jobs_db.job_to_dict(job)
        lines = [f"<b>#{jid}</b> · {_e(job_title(job))}", f"Estado: {STATUS_TEXT.get(job.status, job.status)}"
                 + (f" · {job.progress}%" if job.status in ("processing", "uploading") and job.progress else "")]
        for r in d.get("results") or []:
            lines.append(("✔ " if r.get("ok") else "✘ ") + _e(r.get("tracker", "")) + (f": {_e(r['url'])}" if r.get("url") else f": {_e(r.get('error') or '')}" if r.get("error") else ""))
        if job.error and job.status == JobStatus.FAILED.value:
            lines.append(_e(str(job.error)[:500]))
        rows: Rows = []
        failed_some = any(not r.get("ok") for r in d.get("results") or [])
        if job.status in (JobStatus.FAILED.value, JobStatus.CANCELLED.value) or (job.status == JobStatus.DONE.value and failed_some):
            rows.append([("🔁 Reintentar", f"jb:{jid}:rt")])
        elif not JobStatus(job.status).finished:
            rows.append([("❌ Cancelar", f"jb:{jid}:ca")])
        rows.append([("🔄 Actualizar", f"jb:{jid}:c"), ("📋 Trabajos", "jb:0:l")])
        return "\n".join(lines), rows

"""Shared pieces of the Telegram bot: constants and small text/keyboard helpers."""

from __future__ import annotations

import re

from app import notify
from app.notify import Rows
from app.orm import Job

POLL_SECONDS = 25
LIST_UNFINISHED, LIST_RECENT = 15, 3

STATUS_TEXT = {
    "queued": "en cola", "processing": "preparando",
    "awaiting_review": "esperando tu revisión", "uploading": "subiendo", "done": "completado", "failed": "fallido", "cancelled": "cancelado",
}
HELP = ("🤖 <b>AutoUploadrr</b>\n/trabajos — los trabajos en curso y los que esperan algo de ti\n"
        "/pendientes — solo los que esperan revisión\n/ayuda — este mensaje\n\n"
        "Cuando algo espera tu revisión, el aviso trae los botones para resolverlo aquí.")
TMDB_URL = re.compile(r"themoviedb\.org/(movie|tv)/(\d+)", re.I)
TMDB_ID = re.compile(r"^(\d{1,9})\s*(serie|tv|series|pel[ií]cula|movie)?$", re.I)


class BotError(Exception):
    """Something the person can act on; shown as the answer to the button."""


def _e(value: object) -> str:
    return notify._e(value)


def job_title(job: Job) -> str:
    meta = (job.release or {}).get("meta") or {}
    title = meta.get("title")
    if not title:
        return str(job.source).rstrip("/").rsplit("/", 1)[-1][:80] or f"#{job.id}"
    return f"{title} ({meta['year']})" if meta.get("year") else str(title)


def _chunks(buttons: list[tuple[str, str]], size: int) -> Rows:
    return [buttons[i:i + size] for i in range(0, len(buttons), size)]


def _mark(on: bool, label: str) -> str:
    return f"✓ {label}" if on else label

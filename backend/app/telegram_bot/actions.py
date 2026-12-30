"""What the chat can do: text commands, the job buttons and the TMDb answer."""

from __future__ import annotations

from fastapi import HTTPException
from sqlalchemy import desc, select

from app import jobs as jobs_db
from app import notify
from app.api import jobs as jobs_api
from app.api import review as review_api
from app.db import session_scope
from app.notify import Rows
from app.orm import Job, JobStatus, Role, User
from app.telegram_bot.cards import CardsMixin
from app.telegram_bot.model import (
    HELP,
    LIST_RECENT,
    LIST_UNFINISHED,
    STATUS_TEXT,
    TMDB_ID,
    TMDB_URL,
    BotError,
    _e,
    job_title,
)


class ActionsMixin(CardsMixin):
    # -- text ------------------------------------------------------------------------------

    async def _text(self, client: notify.TelegramClient, tg: notify.TelegramConfig, event: dict) -> None:
        text = event["text"].strip()
        command = text.split()[0].split("@")[0].lower() if text.startswith("/") else ""
        if command in ("/start", "/ayuda", "/help"):
            await client.send(tg.chat_id, HELP)
        elif command in ("/trabajos", "/jobs", "/estado"):
            text, rows = self.overview(only_waiting=False)
            await client.send(tg.chat_id, text, rows=rows)
        elif command == "/pendientes":
            text, rows = self.overview(only_waiting=True)
            await client.send(tg.chat_id, text, rows=rows)
        elif command:
            await client.send(tg.chat_id, "No conozco ese comando.\n\n" + HELP)
        elif (job_id := self._waiting.pop(event["chat"], None)) is not None:
            await self._set_tmdb(client, tg, job_id, text)

    def overview(self, *, only_waiting: bool) -> tuple[str, Rows]:
        waiting = {JobStatus.AWAITING_REVIEW.value}
        with session_scope() as db:
            open_jobs = list(db.scalars(select(Job).where(Job.status.not_in(
                [s.value for s in JobStatus if s.finished])).order_by(desc(Job.id)).limit(LIST_UNFINISHED)))
            recent = [] if only_waiting else list(db.scalars(select(Job).where(Job.status.in_(
                [s.value for s in JobStatus if s.finished])).order_by(desc(Job.id)).limit(LIST_RECENT)))
            shown = [j for j in open_jobs if j.status in waiting] if only_waiting else open_jobs + recent
            rows: Rows = [[(f"#{j.id} · {job_title(j)[:32]} · {STATUS_TEXT.get(j.status, j.status)}", f"jb:{j.id}:c")] for j in shown]
        if not rows:
            return ("✅ No hay nada esperándote." if only_waiting else "No hay trabajos todavía."), []
        head = "⏳ <b>Esperan algo de ti</b>" if only_waiting else "📋 <b>Trabajos</b> (los en curso y los últimos)"
        return head + "\nPulsa uno para verlo.", rows

    # -- buttons ---------------------------------------------------------------------------

    async def _press(self, client: notify.TelegramClient, tg: notify.TelegramConfig, event: dict) -> None:
        parts = event["data"].split(":")
        if parts[0] != "jb" or len(parts) < 3 or not parts[1].isdigit():
            return await client.answer(event["id"], "Botón antiguo")
        job_id, code, arg = int(parts[1]), parts[2], ":".join(parts[3:])
        toast = ""
        try:
            if code == "l":
                text, rows = self.overview(only_waiting=False)
                await client.answer(event["id"], "")
                return await client.edit(tg.chat_id, event["message_id"], text, rows)
            toast = await self._act(client, tg, event, job_id, code, arg)
        except BotError as exc:
            toast = str(exc)
        except HTTPException as exc:                            # the same refusals the panel shows
            toast = str(exc.detail)
        await client.answer(event["id"], toast)
        await self._show(client, tg, job_id, event.get("message_id"), view=code)

    async def _act(self, client: notify.TelegramClient, tg: notify.TelegramConfig, event: dict, job_id: int, code: str, arg: str) -> str:
        job = jobs_db.get_job(job_id)
        if job is None:
            raise BotError("Ese trabajo ya no existe")
        runner = self.app.state.runner
        if code == "apy":
            jobs_api.do_approve(job, jobs_api.Approval(), runner)
            return "Aprobado: se está subiendo"
        if code == "cay":
            jobs_api.do_cancel(job)
            return "Cancelado"
        if code == "rt":
            jobs_api.do_retry(job, runner)
            return "Reintentando"
        if code in ("st", "ss", "sr"):
            return self._set_meta(job_id, code, arg)
        if code == "tm":
            self._waiting[event["chat"]] = job_id
            await client.send(tg.chat_id, "🎬 Escribe el id de TMDb (añade «serie» si es una serie: <code>1399 serie</code>) "
                                          "o pega el enlace de themoviedb.org.")
            return "Esperando el id"
        return ""

    def _set_meta(self, job_id: int, code: str, arg: str) -> str:
        field_name, options = self._meta_options(job_id, code)
        if not arg.isdigit() or int(arg) >= len(options):
            raise BotError("Esa opción ya no existe")
        value = options[int(arg)]
        review_api.set_meta(job_id, review_api.MetaBody(**{field_name: value}), self._admin())
        return f"{value}"

    def _admin(self) -> User:
        with session_scope() as db:
            owner = db.scalar(select(User.id).where(User.role == Role.ADMIN.value).order_by(User.id))
        if owner is None:
            raise BotError("No hay ningún administrador")
        return User(id=owner, email="Telegram", role=Role.ADMIN.value)

    async def _set_tmdb(self, client: notify.TelegramClient, tg: notify.TelegramConfig, job_id: int, text: str) -> None:
        if m := TMDB_URL.search(text):
            kind, tmdb_id = m.group(1).lower(), int(m.group(2))
        elif m := TMDB_ID.match(text):
            kind, tmdb_id = ("tv" if (m.group(2) or "").lower() in ("serie", "series", "tv") else "movie"), int(m.group(1))
        else:
            await client.send(tg.chat_id, "No he entendido ese id. Pulsa «Cambiar TMDb» y prueba otra vez.")
            return
        try:
            await review_api.set_tmdb(job_id, review_api.TmdbBody(tmdb_id=tmdb_id, kind=kind), self._admin())
        except (BotError, HTTPException) as exc:
            await client.send(tg.chat_id, f"⚠️ {_e(exc.detail if isinstance(exc, HTTPException) else exc)}")
            return
        await self._show(client, tg, job_id, None)

    async def _show(self, client: notify.TelegramClient, tg: notify.TelegramConfig, job_id: int, message_id: int | None, view: str = "c") -> None:
        try:
            text, rows = await self.render(job_id, view)
        except BotError as exc:
            text, rows = f"⚠️ {_e(exc)}", []
        if message_id:
            await client.edit(tg.chat_id, message_id, text, rows)
        else:
            await client.send(tg.chat_id, text, rows=rows)

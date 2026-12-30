"""Telegram notifications: message builders and a small Bot API client."""

from __future__ import annotations

import html
import re
from typing import Literal
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, field_validator

API = "https://api.telegram.org"
TOKEN_RE = re.compile(r"^\d{5,}:[A-Za-z0-9_-]{20,}$")
CHAT_RE = re.compile(r"^(-?\d{1,20}|@[A-Za-z0-9_]{5,})$")
MAX_TEXT = 4000  # Telegram refuses messages over 4096 characters

Kind = Literal["review", "done", "failed"]


Rows = list[list[tuple[str, str]]]  # inline keyboard: rows of (label, callback data)


def _markup(rows: Rows) -> dict:
    return {"inline_keyboard": [[{"text": label, "callback_data": data} for label, data in row] for row in rows]}


class TelegramError(RuntimeError):
    """Never carries the bot token: the Bot API puts it in the URL, so messages are built by hand."""


class TelegramConfig(BaseModel):
    enabled: bool = False
    bot_token: str = ""  # stored encrypted, never returned by the API
    chat_id: str = ""
    notify_review: bool = True  # a job is waiting for your approval
    notify_done: bool = True
    notify_failed: bool = True
    link_base_url: str = ""  # where you open the panel, to put a link in the message
    interactive: bool = True  # answer commands and buttons in the chat: choose the format, approve, cancel, retry

    @field_validator("bot_token")
    @classmethod
    def _token(cls, v: str) -> str:
        v = v.strip()
        if v and not TOKEN_RE.match(v):
            raise ValueError("eso no parece un token de bot de Telegram (123456:ABC…)")
        return v

    @field_validator("chat_id")
    @classmethod
    def _chat(cls, v: str) -> str:
        v = v.strip()
        if v and not CHAT_RE.match(v):
            raise ValueError("el chat ID debe ser un número (negativo en los grupos) o @nombrecanal")
        return v

    @field_validator("link_base_url")
    @classmethod
    def _link(cls, v: str) -> str:
        v = v.strip().rstrip("/")
        if not v:
            return ""
        parts = urlsplit(v)
        if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username or parts.password:
            raise ValueError("la dirección del panel debe ser http(s)://host[:puerto] y sin usuario ni contraseña")
        return v

    @property
    def ready(self) -> bool:
        return self.enabled and bool(self.bot_token) and bool(self.chat_id)


class TelegramClient:
    def __init__(self, token: str, *, client: httpx.AsyncClient | None = None):
        self._token = token
        self._client = client or httpx.AsyncClient(timeout=10)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _call(self, method: str, payload: dict) -> dict:
        try:
            resp = await self._client.post(f"{API}/bot{self._token}/{method}", json=payload)
        except httpx.HTTPError as exc:
            # exc's text can include the request URL, and with it the token: keep only its type
            raise TelegramError(f"cannot reach Telegram ({type(exc).__name__})") from None
        try:
            body = resp.json()
        except ValueError:
            raise TelegramError(f"Telegram answered HTTP {resp.status_code}") from None
        if not body.get("ok"):
            raise TelegramError(str(body.get("description") or f"HTTP {resp.status_code}"))
        return body

    async def send(self, chat_id: str, text: str, buttons: list[tuple[str, str]] | None = None, rows: Rows | None = None) -> int | None:
        """`buttons` are (label, callback data) pairs, one per row; `rows` are whole rows of them. Pressing one reaches `callbacks`/`poll`.
        Returns the id of the message sent."""
        payload: dict = {"chat_id": chat_id, "text": text[:MAX_TEXT], "parse_mode": "HTML", "disable_web_page_preview": True}
        keyboard = rows or ([[b] for b in buttons] if buttons else None)
        if keyboard:
            payload["reply_markup"] = _markup(keyboard)
        body = await self._call("sendMessage", payload)
        found = (body.get("result") or {}).get("message_id")
        return int(found) if found is not None else None

    async def edit(self, chat_id: str, message_id: int, text: str, rows: Rows | None = None) -> None:
        """Replace a message (and its buttons) in place, so pressing a button does not pile up messages."""
        payload = {"chat_id": chat_id, "message_id": message_id, "text": text[:MAX_TEXT], "parse_mode": "HTML",
                   "disable_web_page_preview": True, "reply_markup": _markup(rows or [])}
        try:
            await self._call("editMessageText", payload)
        except TelegramError as exc:
            if "not modified" not in str(exc):         # pressing "refresh" on a card that did not change
                raise

    async def poll(self, offset: int | None, timeout: int = 25) -> tuple[list[dict], int | None]:
        """Button presses and text messages since `offset` (long poll), and the offset to ask for next. Each event is
        {kind: "press", id, data, chat, message_id} or {kind: "text", text, chat}."""
        payload: dict = {"timeout": timeout, "allowed_updates": ["callback_query", "message"]}
        if offset is not None:
            payload["offset"] = offset
        body = await self._call("getUpdates", payload)
        found, nxt = [], offset
        for update in body.get("result", []):
            nxt = max(nxt or 0, int(update.get("update_id", 0)) + 1)
            if query := update.get("callback_query"):
                message = query.get("message") or {}
                if query.get("id") and query.get("data"):
                    found.append({"kind": "press", "id": str(query["id"]), "data": str(query["data"]),
                                  "chat": str((message.get("chat") or {}).get("id", "")), "message_id": message.get("message_id")})
            elif (message := update.get("message")) and isinstance(message.get("text"), str):
                found.append({"kind": "text", "text": message["text"], "chat": str((message.get("chat") or {}).get("id", ""))})
        return found, nxt

    async def callbacks(self, offset: int | None, timeout: int = 25) -> tuple[list[dict], int | None]:
        """Button presses since `offset` (long poll): [{id, data, chat}] and the offset to ask for next."""
        payload: dict = {"timeout": timeout, "allowed_updates": ["callback_query"]}
        if offset is not None:
            payload["offset"] = offset
        body = await self._call("getUpdates", payload)
        found, nxt = [], offset
        for update in body.get("result", []):
            nxt = max(nxt or 0, int(update.get("update_id", 0)) + 1)
            query = update.get("callback_query") or {}
            message = query.get("message") or {}
            if query.get("id") and query.get("data"):
                found.append({"id": str(query["id"]), "data": str(query["data"]), "chat": str((message.get("chat") or {}).get("id", ""))})
        return found, nxt

    async def answer(self, callback_id: str, text: str) -> None:
        await self._call("answerCallbackQuery", {"callback_query_id": callback_id, "text": text[:190]})

    async def chats(self) -> list[dict]:
        """Chats that recently wrote to the bot (send it /start first), to find the chat id."""
        body = await self._call("getUpdates", {"timeout": 0, "limit": 100,
                                               "allowed_updates": ["message", "channel_post", "my_chat_member"]})
        seen: dict[int, dict] = {}
        for update in body.get("result", []):
            message = update.get("message") or update.get("channel_post") or update.get("my_chat_member") or {}
            chat = message.get("chat") or {}
            if "id" in chat:
                name = chat.get("title") or " ".join(filter(None, [chat.get("first_name"), chat.get("last_name")])) or chat.get("username") or ""
                seen[chat["id"]] = {"id": str(chat["id"]), "type": chat.get("type", ""), "name": name}
        return list(seen.values())


def _e(value: object) -> str:
    return html.escape(str(value), quote=False)


def message(kind: Kind, job: dict, link_base: str = "", detail: dict | None = None) -> str:
    """The text for one event. Everything from outside (titles, errors) is HTML-escaped."""
    detail = detail or {}
    release = job.get("release") or {}
    meta = release.get("meta") or {}
    title = meta.get("title") or job.get("source", "")
    if meta.get("year"):
        title = f"{title} ({meta['year']})"
    lines: list[str] = []
    if kind == "review":
        lines.append(f"🔎 <b>Listo para revisar</b>\n{_e(title)}")
        if release.get("name"):
            lines.append(f"<code>{_e(release['name'])}</code>")
        if detail.get("warning"):
            lines.append(f"⚠️ {_e(detail['warning'])}")
    elif kind == "done":
        lines.append(f"✅ <b>Trabajo completado</b>\n{_e(title)}")
        for r in job.get("results") or []:
            lines.append(("✔ " if r.get("ok") else "✘ ") + _e(r.get("tracker", "")) + (f": {_e(r['url'])}" if r.get("url") else f": {_e(r.get('error') or '')}" if r.get("error") else ""))
        if job.get("dry_run"):
            lines.append("<i>Prueba (dry-run): no se subió nada.</i>")
    else:
        lines.append(f"❌ <b>Trabajo fallido</b>\n{_e(title)}")
        lines.append(_e(str(detail.get("error") or job.get("error") or "")[:500]))
    if link_base and job.get("id"):
        lines.append(f'<a href="{_e(link_base)}/jobs/{int(job["id"])}">Abrir en el panel</a>')
    return "\n".join(lines)


def review_rows(job_id: int) -> Rows:
    """The buttons under a job that waits for approval. `jb:<job>:<code>` is read by `telegram_bot`."""
    return [[("✅ Aprobar", f"jb:{job_id}:ap"), ("❌ Cancelar", f"jb:{job_id}:ca")],
            [("🎞 Tipo", f"jb:{job_id}:vt"), ("📀 Fuente", f"jb:{job_id}:vs"), ("📺 Resolución", f"jb:{job_id}:vr")],
            [("🎬 Cambiar TMDb", f"jb:{job_id}:tm"), ("🔄 Actualizar", f"jb:{job_id}:c")]]


def notification_rows(kind: Kind, job: dict) -> Rows | None:
    """Buttons for a notification: approve it right there, or retry what failed."""
    job_id = job.get("id")
    if not job_id:
        return None
    if kind == "review":
        return review_rows(int(job_id))
    if kind == "failed" or any(not r.get("ok") for r in job.get("results") or []):
        return [[("🔁 Reintentar", f"jb:{int(job_id)}:rt")]]
    return None

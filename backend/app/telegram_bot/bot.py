"""The Telegram bot: what you do in the panel from the chat.

One long poll (`getUpdates`) serves everything the chat sends: text commands (`/trabajos`), the buttons of the notifications
(approve, cancel, retry, fix the type/source/resolution, change the TMDb match). Buttons carry `jb:<job>:<code>[:<arg>]`.

Only the configured chat is obeyed, and only a numeric chat id: an @channel name cannot be told apart from anyone writing to it.
Use a private chat with the bot (a group lets every member approve uploads).
"""

from __future__ import annotations

import asyncio
import logging

import httpx
from fastapi import FastAPI

from app import notify
from app.settings_store import load_settings
from app.telegram_bot.actions import ActionsMixin
from app.telegram_bot.model import POLL_SECONDS

log = logging.getLogger("aur.telegram_bot")


class TelegramBot(ActionsMixin):
    def __init__(self, app: FastAPI) -> None:
        super().__init__(app)
        self._task: asyncio.Task | None = None

    async def start(self) -> None:
        self._task = asyncio.create_task(self._poll_loop())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)

    # -- polling ---------------------------------------------------------------------------

    async def _poll_loop(self) -> None:
        offset: int | None = None
        while True:
            try:
                tg = load_settings().telegram
                if not tg.ready:
                    offset = None
                    await asyncio.sleep(30)
                    continue
                # the read timeout must outlast the long poll, or every quiet minute ends in an error
                client = notify.TelegramClient(tg.bot_token, client=httpx.AsyncClient(timeout=POLL_SECONDS + 15))
                try:
                    events, offset = await client.poll(offset, POLL_SECONDS)
                    for event in events:
                        await self._dispatch(client, tg, event)
                finally:
                    await client.aclose()
            except asyncio.CancelledError:
                raise
            except Exception as exc:                            # TelegramError never carries the token; others are logged by type
                log.warning("telegram bot: %s", exc if isinstance(exc, notify.TelegramError) else type(exc).__name__)
                await asyncio.sleep(30)

    def _trusted(self, tg: notify.TelegramConfig, event: dict) -> bool:
        return tg.interactive and tg.chat_id.lstrip("-").isdigit() and event["chat"] == tg.chat_id

    async def _dispatch(self, client: notify.TelegramClient, tg: notify.TelegramConfig, event: dict) -> None:
        try:
            if not self._trusted(tg, event):
                if event["kind"] == "press":
                    await client.answer(event["id"], "Este chat no puede dar órdenes")
            elif event["kind"] == "press":
                await self._press(client, tg, event)
            else:
                await self._text(client, tg, event)
        except asyncio.CancelledError:
            raise
        except notify.TelegramError as exc:                     # a message that cannot be edited or sent is only logged
            log.warning("telegram bot: %s", exc)
        except Exception as exc:                                # one bad button must not stop the poll
            log.exception("telegram bot could not handle an update")
            try:
                await client.send(tg.chat_id, f"⚠️ Algo ha fallado ({type(exc).__name__}). Mira el registro del servidor.")
            except notify.TelegramError:
                pass

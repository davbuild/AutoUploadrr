"""The Telegram bot, split by area: `model` (constants and text helpers), `cards` (what is shown), `actions` (commands, buttons,
TMDb) and `bot` (polling and dispatch). Import from here: `from app.telegram_bot import TelegramBot`."""

from app.telegram_bot.bot import TelegramBot
from app.telegram_bot.model import BotError, job_title

__all__ = ["BotError", "TelegramBot", "job_title"]

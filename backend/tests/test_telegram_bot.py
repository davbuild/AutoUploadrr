import httpx
import pytest
import respx

from app import jobs as jobs_db
from app.api import review as review_api
from app.db import session_scope
from app.notify import TelegramClient, TelegramConfig, notification_rows, review_rows
from app.orm import JobStatus, Role, User
from app.settings_store import load_settings, save_settings
from app.telegram_bot import TelegramBot

TOKEN = "123456789:AAE-abcdefghijklmnopqrstuvwxyz012345"
CHAT = "4242"
UPDATES = f"https://api.telegram.org/bot{TOKEN}/getUpdates"
SEND = f"https://api.telegram.org/bot{TOKEN}/sendMessage"
EDIT = f"https://api.telegram.org/bot{TOKEN}/editMessageText"


class FakeClient:
    """Stands in for the Bot API client and keeps what the bot said."""

    def __init__(self):
        self.sent, self.edits, self.answers = [], [], []

    async def send(self, chat_id, text, buttons=None, rows=None):
        self.sent.append((text, rows or [[b] for b in buttons or []]))
        return 1

    async def edit(self, chat_id, message_id, text, rows=None):
        self.edits.append((text, rows or []))

    async def answer(self, callback_id, text):
        self.answers.append(text)

    @property
    def last_buttons(self):
        rows = (self.edits or self.sent)[-1][1]
        return [data for row in rows for _, data in row]


def press(data, chat=CHAT):
    return {"kind": "press", "id": "cb1", "data": data, "chat": chat, "message_id": 9}


def text(value, chat=CHAT):
    return {"kind": "text", "text": value, "chat": chat}


@pytest.fixture
def bot(client, monkeypatch):
    s = load_settings()
    s.telegram = TelegramConfig(enabled=True, bot_token=TOKEN, chat_id=CHAT)
    save_settings(s)
    queued = []
    monkeypatch.setattr(client.app.state.runner, "enqueue", queued.append)
    b = TelegramBot(client.app)
    b.queued = queued
    return b


def make_job(status, release=None):
    with session_scope() as db:
        admin = db.query(User.id).filter(User.role == Role.ADMIN.value).first()[0]
    job_id = jobs_db.new_job(created_by=admin, source="/media/title.mkv", trackers=["EMU"])
    jobs_db.update_job(job_id, status=status, **({"release": release} if release else {}))
    return job_id


RELEASE = {"name": "Movie.2020.1080p.WEB-DL", "meta": {"title": "Movie", "year": 2020, "tmdb_id": 5}, "screenshot_urls": ["a", "b"]}


async def dispatch(bot, fake, event):
    await bot._dispatch(fake, load_settings().telegram, event)


# ---- who may give orders ----------------------------------------------------------------------

async def test_only_the_configured_chat_is_obeyed(bot):
    job = make_job(JobStatus.AWAITING_REVIEW.value)
    jobs_db.update_job(job, release=RELEASE)
    fake = FakeClient()
    await dispatch(bot, fake, press(f"jb:{job}:apy", chat="999"))
    await dispatch(bot, fake, text("/trabajos", chat="999"))
    assert jobs_db.get_job(job).status == JobStatus.AWAITING_REVIEW.value and not fake.sent and not fake.edits
    assert fake.answers == ["Este chat no puede dar órdenes"]


async def test_a_channel_name_never_gets_to_give_orders(bot):
    s = load_settings()
    s.telegram = TelegramConfig(enabled=True, bot_token=TOKEN, chat_id="@mychannel")
    save_settings(s)
    job = make_job(JobStatus.AWAITING_REVIEW.value)
    jobs_db.update_job(job, release=RELEASE)
    fake = FakeClient()
    await dispatch(bot, fake, press(f"jb:{job}:apy", chat="@mychannel"))
    assert jobs_db.get_job(job).status == JobStatus.AWAITING_REVIEW.value


async def test_it_can_be_turned_off(bot):
    s = load_settings()
    s.telegram.interactive = False
    save_settings(s)
    job = make_job(JobStatus.AWAITING_REVIEW.value)
    jobs_db.update_job(job, release=RELEASE)
    await dispatch(bot, FakeClient(), press(f"jb:{job}:apy"))
    assert jobs_db.get_job(job).status == JobStatus.AWAITING_REVIEW.value


# ---- commands --------------------------------------------------------------------------------

async def test_the_jobs_command_lists_what_runs_and_what_waits(bot):
    waiting = make_job(JobStatus.AWAITING_REVIEW.value, release={"name": "Dune", "meta": {"title": "Dune", "year": 2021}})
    done = make_job(JobStatus.DONE.value)
    fake = FakeClient()
    await dispatch(bot, fake, text("/trabajos"))
    body, rows = fake.sent[-1]
    labels = [label for row in rows for label, _ in row]
    assert any("Dune (2021)" in label and "esperando tu revisión" in label for label in labels)
    assert f"jb:{waiting}:c" in fake.last_buttons and f"jb:{done}:c" in fake.last_buttons
    await dispatch(bot, fake, text("/pendientes"))
    assert f"jb:{done}:c" not in fake.last_buttons and f"jb:{waiting}:c" in fake.last_buttons


async def test_help_and_unknown_commands(bot):
    fake = FakeClient()
    await dispatch(bot, fake, text("/start"))
    await dispatch(bot, fake, text("/nada@MiBot"))
    assert "/trabajos" in fake.sent[0][0] and fake.sent[1][0].startswith("No conozco")


# ---- review ----------------------------------------------------------------------------------

async def test_approving_asks_first_and_then_queues_the_job(bot):
    job = make_job(JobStatus.AWAITING_REVIEW.value)
    jobs_db.update_job(job, release=RELEASE)
    fake = FakeClient()
    await dispatch(bot, fake, press(f"jb:{job}:ap"))
    assert "¿Subir" in fake.edits[-1][0] and jobs_db.get_job(job).status == JobStatus.AWAITING_REVIEW.value
    assert f"jb:{job}:apy" in fake.last_buttons
    await dispatch(bot, fake, press(f"jb:{job}:apy"))
    assert jobs_db.get_job(job).status == JobStatus.QUEUED.value and bot.queued == [job]
    assert fake.answers[-1] == "Aprobado: se está subiendo"


async def test_a_second_approval_is_refused_like_in_the_panel(bot):
    job = make_job(JobStatus.AWAITING_REVIEW.value)
    jobs_db.update_job(job, release=RELEASE)
    fake = FakeClient()
    await dispatch(bot, fake, press(f"jb:{job}:apy"))
    await dispatch(bot, fake, press(f"jb:{job}:apy"))
    assert fake.answers[-1] == "El trabajo no está esperando revisión" and bot.queued == [job]


async def test_cancelling_asks_first(bot):
    job = make_job(JobStatus.AWAITING_REVIEW.value)
    jobs_db.update_job(job, release=RELEASE)
    fake = FakeClient()
    await dispatch(bot, fake, press(f"jb:{job}:ca"))
    assert "¿Cancelar" in fake.edits[-1][0] and jobs_db.get_job(job).status == JobStatus.AWAITING_REVIEW.value
    await dispatch(bot, fake, press(f"jb:{job}:cay"))
    assert jobs_db.get_job(job).status == JobStatus.CANCELLED.value


async def test_a_failed_job_can_be_retried_from_its_card(bot):
    job = make_job(JobStatus.FAILED.value)
    jobs_db.update_job(job, error="boom")
    fake = FakeClient()
    await dispatch(bot, fake, press(f"jb:{job}:c"))
    assert f"jb:{job}:rt" in fake.last_buttons and "boom" in fake.edits[-1][0]
    await dispatch(bot, fake, press(f"jb:{job}:rt"))
    assert jobs_db.get_job(job).status == JobStatus.QUEUED.value and bot.queued == [job]


async def test_the_review_card_shows_the_release_and_warns_without_a_tmdb_match(bot):
    job = make_job(JobStatus.AWAITING_REVIEW.value)
    jobs_db.update_job(job, release={**RELEASE, "meta": {"title": "A <b>x</b>", "year": 1999}})
    body, _ = await bot.render(job)
    assert "A &lt;b&gt;x&lt;/b&gt; (1999)" in body and "Capturas: 2" in body and "Sin coincidencia en TMDb" in body


async def test_the_tmdb_id_is_asked_for_and_applied(bot, monkeypatch):
    job = make_job(JobStatus.AWAITING_REVIEW.value)
    jobs_db.update_job(job, release=RELEASE)
    calls = []

    async def fake_set_tmdb(job_id, body, user):
        calls.append((job_id, body.tmdb_id, body.kind, user.role))

    monkeypatch.setattr(review_api, "set_tmdb", fake_set_tmdb)
    fake = FakeClient()
    await dispatch(bot, fake, press(f"jb:{job}:tm"))
    assert "id de TMDb" in fake.sent[-1][0]
    await dispatch(bot, fake, text("1399 serie"))
    assert calls == [(job, 1399, "tv", "admin")]
    await dispatch(bot, fake, press(f"jb:{job}:tm"))
    await dispatch(bot, fake, text("https://www.themoviedb.org/movie/603-the-matrix"))
    assert calls[-1][1:3] == (603, "movie")
    await dispatch(bot, fake, text("hola"))                       # nothing is being asked now: ignored
    assert len(calls) == 2


# ---- client and buttons ------------------------------------------------------------------------

@respx.mock
async def test_poll_reads_buttons_and_messages_and_send_returns_the_message_id():
    respx.post(UPDATES).mock(return_value=httpx.Response(200, json={"ok": True, "result": [
        {"update_id": 5, "callback_query": {"id": "c", "data": "jb:1:ap", "message": {"message_id": 7, "chat": {"id": 42}}}},
        {"update_id": 6, "message": {"text": "/trabajos", "chat": {"id": 42}}},
        {"update_id": 7, "message": {"photo": [], "chat": {"id": 42}}}]}))
    events, nxt = await TelegramClient(TOKEN).poll(None)
    assert nxt == 8 and events == [{"kind": "press", "id": "c", "data": "jb:1:ap", "chat": "42", "message_id": 7},
                                   {"kind": "text", "text": "/trabajos", "chat": "42"}]
    respx.post(SEND).mock(return_value=httpx.Response(200, json={"ok": True, "result": {"message_id": 11}}))
    assert await TelegramClient(TOKEN).send("42", "hi", rows=[[("a", "x"), ("b", "y")]]) == 11
    assert b'"callback_data":"y"' in respx.calls.last.request.content.replace(b" ", b"")


@respx.mock
async def test_editing_an_unchanged_card_is_not_an_error():
    respx.post(EDIT).mock(return_value=httpx.Response(400, json={"ok": False, "description": "Bad Request: message is not modified"}))
    await TelegramClient(TOKEN).edit("42", 7, "same")


def test_buttons_fit_in_telegrams_64_bytes_and_notifications_carry_them():
    assert all(len(data.encode()) <= 64 for row in review_rows(123456789) for _, data in row)
    assert notification_rows("review", {"id": 3}) == review_rows(3)
    assert notification_rows("failed", {"id": 3})[0][0][1] == "jb:3:rt"
    assert notification_rows("done", {"id": 3, "results": [{"ok": True}]}) is None
    assert notification_rows("done", {"id": 3, "results": [{"ok": True}, {"ok": False}]})[0][0][1] == "jb:3:rt"

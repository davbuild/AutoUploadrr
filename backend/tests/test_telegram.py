import logging
import shutil
import subprocess
import time

import httpx
import pytest
import respx

from app.notify import TelegramClient, TelegramConfig, TelegramError, message
from tests.test_api import CONFIG_TEXT

TOKEN = "123456789:AAE-abcdefghijklmnopqrstuvwxyz012345"
SEND = f"https://api.telegram.org/bot{TOKEN}/sendMessage"
UPDATES = f"https://api.telegram.org/bot{TOKEN}/getUpdates"


# ---- config validation -----------------------------------------------------------------------

@pytest.mark.parametrize("bad", [{"bot_token": "not-a-token"}, {"chat_id": "abc"}, {"chat_id": "@x"},
                                 {"link_base_url": "ftp://x"}, {"link_base_url": "https://user:pw@panel"},
                                 {"link_base_url": "javascript:alert(1)"}])
def test_config_rejects_bad_values(bad):
    with pytest.raises(ValueError):
        TelegramConfig(**bad)


def test_config_accepts_typical_values_and_normalises():
    cfg = TelegramConfig(enabled=True, bot_token=f" {TOKEN} ", chat_id="-1001234567890", link_base_url="http://192.168.1.10:8000/")
    assert cfg.bot_token == TOKEN and cfg.link_base_url == "http://192.168.1.10:8000" and cfg.ready
    assert TelegramConfig(chat_id="@my_channel").chat_id == "@my_channel"
    assert not TelegramConfig(enabled=True, bot_token=TOKEN).ready  # no chat yet


def test_http_client_logs_cannot_carry_secrets_in_urls(client, caplog):
    # The fixture built the app; httpx must not log request URLs (bot token, imgbb/TMDb keys) at INFO.
    with caplog.at_level(logging.DEBUG):
        logging.getLogger("httpx").info("HTTP Request: POST https://api.telegram.org/bot%s/sendMessage", TOKEN)
        logging.getLogger("httpcore").debug("connect_tcp.started host='api.telegram.org'")
    assert TOKEN not in caplog.text
    assert logging.getLogger("httpx").level == logging.WARNING


# ---- messages ----------------------------------------------------------------------------------

JOB = {"id": 7, "source": "/media/x.mkv", "error": None, "dry_run": False, "results": [],
       "release": {"name": "Movie.2020.1080p", "meta": {"title": "A <b>Movie</b> & Co", "year": 2020}}}


def test_messages_escape_html_and_link_to_the_job():
    text = message("review", JOB, "http://panel:8000", {"warning": "sin <TMDb>"})
    assert "A &lt;b&gt;Movie&lt;/b&gt; &amp; Co (2020)" in text and "sin &lt;TMDb&gt;" in text
    assert '<a href="http://panel:8000/jobs/7">' in text
    assert "<a href" not in message("review", JOB, "")  # no panel address configured, no link


def test_done_and_failed_messages():
    done = message("done", {**JOB, "results": [{"tracker": "EMU", "ok": True, "url": "https://e/1"},
                                               {"tracker": "TTR", "ok": False, "error": "duplicate"}], "dry_run": True})
    assert "✔ EMU: https://e/1" in done and "✘ TTR: duplicate" in done and "dry-run" in done
    failed = message("failed", JOB, detail={"error": "x" * 900})
    assert failed.count("x") == 500  # long errors are cut


# ---- client --------------------------------------------------------------------------------------

@respx.mock
async def test_send_uses_html_mode_and_reports_telegram_errors():
    route = respx.post(SEND).mock(return_value=httpx.Response(200, json={"ok": True}))
    await TelegramClient(TOKEN).send("42", "hi")
    sent = route.calls.last.request
    assert b'"parse_mode":"HTML"' in sent.content.replace(b" ", b"") and b'"chat_id":"42"' in sent.content.replace(b" ", b"")

    respx.post(SEND).mock(return_value=httpx.Response(400, json={"ok": False, "description": "Bad Request: chat not found"}))
    with pytest.raises(TelegramError, match="chat not found"):
        await TelegramClient(TOKEN).send("42", "hi")


@respx.mock
async def test_network_errors_never_leak_the_token():
    respx.post(SEND).mock(side_effect=httpx.ConnectError(f"failed to connect to {SEND}"))
    with pytest.raises(TelegramError) as info:
        await TelegramClient(TOKEN).send("42", "hi")
    assert TOKEN not in str(info.value) and "ConnectError" in str(info.value)


@respx.mock
async def test_chats_are_deduplicated():
    respx.post(UPDATES).mock(return_value=httpx.Response(200, json={"ok": True, "result": [
        {"message": {"chat": {"id": 5, "type": "private", "first_name": "Ana", "last_name": "P"}}},
        {"message": {"chat": {"id": 5, "type": "private", "first_name": "Ana"}}},
        {"channel_post": {"chat": {"id": -100, "type": "channel", "title": "Canal"}}},
    ]}))
    chats = await TelegramClient(TOKEN).chats()
    assert {c["id"] for c in chats} == {"5", "-100"} and {c["name"] for c in chats} == {"Ana", "Canal"}


# ---- settings API ----------------------------------------------------------------------------------

def _save(client, headers, **kw):
    body = {"enabled": True, "bot_token": TOKEN, "chat_id": "42", "link_base_url": "http://panel:8000", **kw}
    return client.put("/api/settings/general", headers=headers, json={"telegram": body})


def test_saving_telegram_hides_the_token_and_keeps_it_when_left_empty(client, admin_headers):
    view = _save(client, admin_headers).json()["telegram"]
    assert view["enabled"] and view["token_set"] and view["chat_id"] == "42" and view["notify_review"]
    assert TOKEN not in client.get("/api/settings", headers=admin_headers).text

    again = _save(client, admin_headers, bot_token=None, notify_done=False).json()["telegram"]
    assert again["token_set"] and again["notify_done"] is False  # token kept, toggle changed
    gone = _save(client, admin_headers, enabled=False, bot_token=None, forget_token=True).json()["telegram"]
    assert gone["token_set"] is False and gone["enabled"] is False


def test_saving_telegram_validates(client, admin_headers):
    assert _save(client, admin_headers, bot_token="nope").status_code == 422
    assert _save(client, admin_headers, chat_id="not a chat").status_code == 422
    assert _save(client, admin_headers, link_base_url="ftp://x").status_code == 422
    assert _save(client, admin_headers, chat_id="").status_code == 422  # enabled needs a chat
    assert client.get("/api/settings", headers=admin_headers).json()["telegram"]["enabled"] is False  # nothing saved


@respx.mock
def test_test_message_uses_the_values_on_screen_or_the_saved_ones(client, admin_headers):
    route = respx.post(SEND).mock(return_value=httpx.Response(200, json={"ok": True}))
    assert client.post("/api/settings/telegram/test", headers=admin_headers, json={"bot_token": TOKEN, "chat_id": "42"}).json() == {"ok": True}
    assert route.called

    assert client.post("/api/settings/telegram/test", headers=admin_headers, json={}).status_code == 422  # nothing to use yet
    _save(client, admin_headers)
    assert client.post("/api/settings/telegram/test", headers=admin_headers, json={}).status_code == 200  # falls back to saved

    respx.post(SEND).mock(return_value=httpx.Response(401, json={"ok": False, "description": "Unauthorized"}))
    bad = client.post("/api/settings/telegram/test", headers=admin_headers, json={})
    assert bad.status_code == 502 and "Unauthorized" in bad.json()["detail"] and TOKEN not in bad.text


@respx.mock
def test_detect_chats_endpoint(client, admin_headers):
    respx.post(UPDATES).mock(return_value=httpx.Response(200, json={"ok": True, "result": [
        {"message": {"chat": {"id": 99, "type": "private", "first_name": "Yo"}}}]}))
    out = client.post("/api/settings/telegram/chats", headers=admin_headers, json={"bot_token": TOKEN}).json()
    assert out == [{"id": "99", "type": "private", "name": "Yo"}]
    assert client.post("/api/settings/telegram/chats", headers=admin_headers, json={}).status_code == 422


def test_telegram_settings_need_admin(client, admin_headers):
    client.post("/api/users", headers=admin_headers, json={"email": "u@example.com", "password": "a-long-password-1"})
    token = client.post("/api/auth/login", json={"email": "u@example.com", "password": "a-long-password-1"}).json()["token"]
    user = {"Authorization": f"Bearer {token}"}
    assert client.post("/api/settings/telegram/test", headers=user, json={}).status_code == 403
    assert client.post("/api/settings/telegram/chats", headers=user, json={}).status_code == 403


# ---- notifications during a real job ----------------------------------------------------------------

def _wait(client, headers, job_id, wanted):
    state = {}
    for _ in range(80):
        state = client.get(f"/api/jobs/{job_id}", headers=headers).json()
        if state["status"] in wanted:
            break
        time.sleep(0.5)
    return state


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg needed for the sample video")
@respx.mock(assert_all_called=False)
def test_review_and_failure_notifications_are_sent_without_leaking_the_token(respx_mock, client, admin_headers, tmp_path, caplog):
    respx_mock.route(host="127.0.0.1").pass_through()
    send = respx_mock.post(SEND).mock(return_value=httpx.Response(200, json={"ok": True}))
    respx_mock.get("https://fake.example/api/torrents/filter").mock(return_value=httpx.Response(200, json={"data": []}))
    client.post("/api/settings/import", headers=admin_headers, json={"content": CONFIG_TEXT})
    _save(client, admin_headers, notify_done=False)

    media = tmp_path / "data" / "media"
    media.mkdir(parents=True, exist_ok=True)
    video = media / "Some.Movie.2020.1080p.WEB-DL.H.264-GRP.mkv"
    subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i", "testsrc=duration=3:size=320x240:rate=10", str(video)],
                   check=True, capture_output=True)

    with caplog.at_level(logging.DEBUG):
        job = client.post("/api/jobs", headers=admin_headers,
                          json={"source": str(video), "trackers": ["FAKE"], "dry_run": True, "review": True}).json()
        assert _wait(client, admin_headers, job["id"], {"awaiting_review", "failed"})["status"] == "awaiting_review"
        time.sleep(1)
        texts = [c.request.content.decode() for c in send.calls]
        assert len(texts) == 1 and "Listo para revisar" in texts[0] and f"http://panel:8000/jobs/{job['id']}" in texts[0].replace("\\/", "/")

        # cancelling sends nothing; a failed job does (no configured tracker -> fails at publish)
        client.post(f"/api/jobs/{job['id']}/cancel", headers=admin_headers)
        time.sleep(0.5)
        assert send.call_count == 1

    assert TOKEN not in caplog.text
    events = client.get(f"/api/jobs/{job['id']}/events", headers=admin_headers).json()
    assert TOKEN not in str(events)


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg needed for the sample video")
@respx.mock(assert_all_called=False)
def test_a_telegram_outage_never_breaks_the_job(respx_mock, client, admin_headers, tmp_path):
    respx_mock.route(host="127.0.0.1").pass_through()
    respx_mock.post(SEND).mock(side_effect=httpx.ConnectError("down"))
    client.post("/api/settings/import", headers=admin_headers, json={"content": CONFIG_TEXT})
    _save(client, admin_headers)
    media = tmp_path / "data" / "media"
    media.mkdir(parents=True, exist_ok=True)
    video = media / "Some.Movie.2020.1080p.WEB-DL.H.264-GRP.mkv"
    subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i", "testsrc=duration=3:size=320x240:rate=10", str(video)],
                   check=True, capture_output=True)
    job = client.post("/api/jobs", headers=admin_headers,
                      json={"source": str(video), "trackers": ["FAKE"], "dry_run": True, "review": True}).json()
    assert _wait(client, admin_headers, job["id"], {"awaiting_review", "failed"})["status"] == "awaiting_review"
    time.sleep(1)
    events = [e["message"] for e in client.get(f"/api/jobs/{job['id']}/events", headers=admin_headers).json()]
    assert any(m.startswith("No se pudo enviar el aviso de Telegram: cannot reach Telegram (ConnectError)") for m in events)

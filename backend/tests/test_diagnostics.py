import httpx
import pytest
import qbittorrentapi
import respx

from app import diagnostics
from app.config import get_settings
from app.diagnostics import run_diagnostics
from app.settings_store import load_settings, save_settings

CONFIG = "config = {'TRACKERS': {'EMU': {'announce_url': 'https://emu.example/a/PASSKEY123', 'api_key': 'tracker-secret-key'}}}"
QBIT = {"host": "qbit.local", "port": 8080, "username": "u", "password": "qbit-secret-pass"}
TMDB_KEY = "a" * 32
BOT = "123456:" + "Abc_def-" * 5


def _by_id(items):
    return {i["id"]: i for i in items}


def _configure(client, headers, **general):
    client.post("/api/settings/import", headers=headers, json={"content": CONFIG})
    if general:
        assert client.put("/api/settings/general", headers=headers, json=general).status_code == 200


class FakeQbit:
    version: str | None = "v4.6.7"
    error: Exception | None = None

    def __init__(self, **conn):
        pass

    def __enter__(self):
        if FakeQbit.error:
            raise FakeQbit.error
        return self

    def __exit__(self, *exc):
        return False

    def app_version(self):
        return FakeQbit.version


@pytest.fixture(autouse=True)
def fake_qbit(monkeypatch):
    FakeQbit.version, FakeQbit.error = "v4.6.7", None
    monkeypatch.setattr("app.diagnostics.qbittorrentapi.Client", FakeQbit)


def _mock_world(*, tmdb=200, tracker=200, host=200, bot_ok=True):
    respx.get("https://api.themoviedb.org/3/configuration").mock(return_value=httpx.Response(tmdb, json={}))
    respx.get("https://emu.example/api/torrents/filter").mock(return_value=httpx.Response(tracker, json={"data": []}))
    respx.get("https://api.imgbb.com").mock(return_value=httpx.Response(host, text="ok"))
    respx.post(f"https://api.telegram.org/bot{BOT}/getMe").mock(
        return_value=httpx.Response(200, json={"ok": True, "result": {"username": "aur_bot"}}) if bot_ok
        else httpx.Response(401, json={"ok": False, "description": "Unauthorized"}))


# ---- a fully working setup -----------------------------------------------------------------------------------------

@respx.mock
async def test_everything_configured_and_working(client, admin_headers):
    _configure(client, admin_headers, tmdb_api_key=TMDB_KEY, image_hosts=[{"kind": "imgbb", "api_key": "host-secret"}],
               qbit=QBIT, telegram={"enabled": True, "bot_token": BOT, "chat_id": "42", "notify_review": True, "notify_done": True,
                                    "notify_failed": True, "link_base_url": ""})
    _mock_world()
    items = _by_id(await run_diagnostics(get_settings(), load_settings()))
    assert items["tmdb"]["status"] == "ok" and items["qbit"]["status"] == "ok" and "v4.6.7" in items["qbit"]["message"]
    assert items["telegram"]["status"] == "ok" and "@aur_bot" in items["telegram"]["message"]
    assert items["host-imgbb"]["status"] == "ok" and "no se prueba" in items["host-imgbb"]["message"]
    assert items["tracker-EMU"]["status"] in {"ok", "warn"}                       # ids can not be confirmed with an empty tracker
    assert items["folders"]["status"] == "ok" and all(isinstance(i["ms"], int) for i in items.values())
    assert {i["group"] for i in items.values()} == {"Sistema", "Servicios", "Trackers"}


# ---- each failure says what to fix ----------------------------------------------------------------------------------

@respx.mock
async def test_a_rejected_tmdb_key(client, admin_headers):
    _configure(client, admin_headers, tmdb_api_key=TMDB_KEY)
    _mock_world(tmdb=401)
    item = _by_id(await run_diagnostics(get_settings(), load_settings()))["tmdb"]
    assert item["status"] == "fail" and "rechazó la clave" in item["message"]


async def test_missing_services_are_reported_without_failing(client, admin_headers):
    items = _by_id(await run_diagnostics(get_settings(), load_settings()))
    assert items["tmdb"]["status"] == "warn" and "revisión" in items["tmdb"]["message"]
    assert items["qbit"]["status"] == "skipped" and items["telegram"]["status"] == "skipped"
    assert items["hosts"]["status"] == "warn" and items["trackers"]["status"] == "warn"


@pytest.mark.parametrize("error, text", [
    (qbittorrentapi.LoginFailed("bad"), "rechazó el usuario o la contraseña"),
    (qbittorrentapi.Forbidden403Error("banned"), "denegó el acceso"),
    (qbittorrentapi.APIConnectionError("down"), "no responde en qbit.local:8080"),
    (qbittorrentapi.APIError("weird"), "devolvió un error (APIError)"),
])
async def test_qbittorrent_failures(client, admin_headers, error, text):
    _configure(client, admin_headers, qbit=QBIT)
    FakeQbit.error = error
    item = _by_id(await run_diagnostics(get_settings(), load_settings()))["qbit"]
    assert item["status"] == "fail" and text in item["message"]


@respx.mock
async def test_a_bad_telegram_token_and_a_missing_chat(client, admin_headers):
    base = {"enabled": True, "bot_token": BOT, "chat_id": "", "notify_review": True, "notify_done": True, "notify_failed": True, "link_base_url": ""}
    _configure(client, admin_headers)
    _mock_world(bot_ok=False)
    client.put("/api/settings/general", headers=admin_headers, json={"telegram": {**base, "chat_id": "42"}})
    bad = _by_id(await run_diagnostics(get_settings(), load_settings()))["telegram"]
    assert bad["status"] == "fail" and "Unauthorized" in bad["message"] and BOT not in bad["message"]
    respx.clear()
    _mock_world(bot_ok=True)
    cfg = load_settings()                                  # the API refuses to enable it without a chat, so edit the stored settings
    cfg.telegram = cfg.telegram.model_copy(update={"chat_id": ""})
    save_settings(cfg)
    nochat = _by_id(await run_diagnostics(get_settings(), load_settings()))["telegram"]
    assert nochat["status"] == "warn" and "falta el chat ID" in nochat["message"]


@respx.mock
async def test_tracker_and_host_problems(client, admin_headers):
    _configure(client, admin_headers, image_hosts=[{"kind": "imgbb", "api_key": "host-secret"}, {"kind": "pixhost", "api_key": ""}])
    _mock_world(tracker=401, host=503)
    respx.get("https://api.pixhost.to").mock(side_effect=httpx.ConnectError("dns failure for https://api.pixhost.to?key=SECRET"))
    items = _by_id(await run_diagnostics(get_settings(), load_settings()))
    assert items["tracker-EMU"]["status"] == "fail" and "API key" in items["tracker-EMU"]["message"]
    assert items["host-imgbb"]["status"] == "warn" and "503" in items["host-imgbb"]["message"]
    assert items["host-pixhost"]["status"] == "fail" and "ConnectError" in items["host-pixhost"]["message"] and "SECRET" not in items["host-pixhost"]["message"]


# ---- the machine ---------------------------------------------------------------------------------------------------

async def test_missing_tools_fail_clearly(client, admin_headers, monkeypatch):
    monkeypatch.setattr("app.diagnostics.shutil.which", lambda name: None)
    monkeypatch.setattr("app.diagnostics.MediaInfo.can_parse", staticmethod(lambda: False))
    items = _by_id(await run_diagnostics(get_settings(), load_settings()))
    assert items["ffmpeg"]["status"] == "fail" and "capturas" in items["ffmpeg"]["message"]
    assert items["mediainfo"]["status"] == "fail"


async def test_an_unwritable_folder_and_low_space(client, admin_headers, monkeypatch):
    _configure(client, admin_headers, min_free_gb=99999)
    low = _by_id(await run_diagnostics(get_settings(), load_settings()))["folders"]
    assert low["status"] == "warn" and "se rechazarán" in low["message"]
    monkeypatch.setattr("app.diagnostics._writable", lambda folder: False)
    broken = _by_id(await run_diagnostics(get_settings(), load_settings()))["folders"]
    assert broken["status"] == "fail" and "permisos" in broken["message"]


async def test_a_crashing_or_hanging_check_does_not_hide_the_rest(client, admin_headers, monkeypatch):
    async def boom():
        raise RuntimeError("secret detail: tracker-secret-key")

    async def hang():
        import asyncio
        await asyncio.sleep(60)

    monkeypatch.setattr(diagnostics, "check_mediainfo", boom)
    monkeypatch.setattr(diagnostics, "check_ffmpeg", hang)
    monkeypatch.setattr(diagnostics, "TIMEOUT", 0.2)
    items = _by_id(await run_diagnostics(get_settings(), load_settings()))
    assert items["mediainfo"] == {**items["mediainfo"], "status": "fail", "message": "La comprobación falló (RuntimeError)."}
    assert items["ffmpeg"]["status"] == "fail" and "No respondió" in items["ffmpeg"]["message"]
    assert items["folders"]["status"] == "ok"


# ---- the endpoint ---------------------------------------------------------------------------------------------------

@respx.mock
def test_the_endpoint_and_that_no_secret_comes_back(client, admin_headers):
    _configure(client, admin_headers, tmdb_api_key=TMDB_KEY, qbit=QBIT, image_hosts=[{"kind": "imgbb", "api_key": "host-secret"}])
    _mock_world()
    out = client.post("/api/settings/diagnostics", headers=admin_headers)
    assert out.status_code == 200 and isinstance(out.json()["ok"], bool) and len(out.json()["items"]) >= 8
    for secret in (TMDB_KEY, "qbit-secret-pass", "tracker-secret-key", "PASSKEY123", "host-secret", BOT):
        assert secret not in out.text


def test_only_admins_run_it(client, admin_headers):
    assert client.post("/api/settings/diagnostics").status_code == 401
    client.post("/api/users", headers=admin_headers, json={"email": "u@example.com", "password": "a-long-password-1"})
    token = client.post("/api/auth/login", json={"email": "u@example.com", "password": "a-long-password-1"}).json()["token"]
    assert client.post("/api/settings/diagnostics", headers={"Authorization": f"Bearer {token}"}).status_code == 403

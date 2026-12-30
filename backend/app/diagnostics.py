"""One-click checks of everything the app depends on, so a wrong key, address or missing tool shows up before a job does.

Nothing here publishes or changes anything: no image is uploaded to a host, no message is sent to Telegram, nothing is added to
qBittorrent. Each check answers with a status (ok / warn / fail / skipped) and a short Spanish message that never repeats a key,
a password or the text of a network error (those can carry addresses with secrets in them).
"""

from __future__ import annotations

import asyncio
import shutil
import subprocess
import tempfile
import time
from collections.abc import Awaitable, Callable
from functools import partial
from pathlib import Path

import httpx
import qbittorrentapi
from pymediainfo import MediaInfo

from app.config import Settings
from app.diskspace import GIB, disk_usage
from app.notify import TelegramClient, TelegramError
from app.settings_store import AppSettings
from app.uploader.imagehost import _CHEVERETO_URLS, IMAGE_HOST_KINDS
from app.uploader.tmdb import TmdbClient, TmdbError
from app.uploader.trackers.unit3d import Unit3dTracker

TIMEOUT = 20.0
Result = tuple[str, str]          # (status, message)

HOST_URLS = {"imgbb": "https://api.imgbb.com", "pixhost": "https://api.pixhost.to", "imgbox": "https://imgbox.com", "ptpimg": "https://ptpimg.me", **_CHEVERETO_URLS}


def _run(command: list[str]) -> str:
    out = subprocess.run(command, capture_output=True, text=True, timeout=10, check=False)
    return out.stdout + out.stderr


# ---- system ---------------------------------------------------------------------------------------------------

async def check_ffmpeg() -> Result:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return "fail", "No se encuentra ffmpeg: sin él no hay capturas."
    first = (await asyncio.to_thread(_run, [ffmpeg, "-hide_banner", "-version"])).splitlines()[0:1]
    filters = await asyncio.to_thread(_run, [ffmpeg, "-hide_banner", "-filters"])
    version = first[0].split("Copyright")[0].strip() if first else "ffmpeg"
    if " zscale " not in filters or " tonemap " not in filters:
        return "warn", f"{version}. Sin los filtros zscale/tonemap: las capturas de vídeos HDR saldrán apagadas."
    return "ok", f"{version}, con tone-mapping para HDR."


async def check_mediainfo() -> Result:
    ok = await asyncio.to_thread(MediaInfo.can_parse)
    return ("ok", "La biblioteca MediaInfo funciona.") if ok else ("fail", "No se encuentra la biblioteca MediaInfo (libmediainfo).")


def _writable(folder: Path) -> bool:
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=folder, prefix=".aur-check-"):
            return True
    except OSError:
        return False


async def check_folders(settings: Settings, cfg: AppSettings) -> Result:
    problems = [name for name, folder in (("datos", settings.data_dir), ("subidas", settings.upload_root))
                if not await asyncio.to_thread(_writable, folder)]
    if problems:
        return "fail", f"No se puede escribir en la carpeta de {' ni en la de '.join(problems)}: revisa los permisos del volumen."
    free = (await asyncio.to_thread(disk_usage, settings.upload_root)).free
    text = f"Se puede escribir en datos y subidas. Libre: {free / GIB:.1f} GB."
    if cfg.min_free_gb and free < cfg.min_free_gb * GIB:
        return "warn", text + f" Por debajo del mínimo configurado ({cfg.min_free_gb:g} GB): las subidas desde el navegador se rechazarán."
    return "ok", text


# ---- services -------------------------------------------------------------------------------------------------

async def check_tmdb(cfg: AppSettings) -> Result:
    if not cfg.tmdb_api_key:
        return "warn", "Sin clave de TMDb: los releases no tendrán ficha y siempre pedirán revisión."
    client = TmdbClient(cfg.tmdb_api_key)
    try:
        await client._get("/configuration")
    except TmdbError as exc:
        return "fail", "TMDb rechazó la clave: revísala en Ajustes." if "401" in str(exc) else "TMDb no respondió bien."
    finally:
        await client._client.aclose()
    return "ok", "La clave de TMDb es válida."


async def check_image_host(kind: str, key: str) -> Result:
    if IMAGE_HOST_KINDS.get(kind, True) and not key:
        return "fail", "Falta la API key."
    url = HOST_URLS.get(kind)
    if not url:
        return "warn", "Host desconocido."
    try:
        async with httpx.AsyncClient(timeout=10, follow_redirects=True) as client:
            response = await client.get(url)
    except httpx.HTTPError as exc:
        return "fail", f"No responde ({type(exc).__name__})."
    note = "La clave no se prueba para no publicar ninguna imagen." if IMAGE_HOST_KINDS.get(kind, True) else "No necesita clave."
    return ("ok", f"Responde (HTTP {response.status_code}). {note}") if response.status_code < 500 else ("warn", f"Responde con HTTP {response.status_code}.")


def _qbit_probe(cfg: AppSettings) -> Result:
    q = cfg.qbit
    assert q is not None
    try:
        with qbittorrentapi.Client(host=q.host, port=q.port, username=q.username, password=q.password,
                                   VERIFY_WEBUI_CERTIFICATE=q.verify_certificate) as client:
            version = client.app_version()
    except qbittorrentapi.LoginFailed:
        return "fail", "qBittorrent rechazó el usuario o la contraseña."
    except qbittorrentapi.Forbidden403Error:
        return "fail", "qBittorrent denegó el acceso (¿IP bloqueada por intentos fallidos?)."
    except qbittorrentapi.APIConnectionError:
        return "fail", f"qBittorrent no responde en {q.host}:{q.port}."
    except qbittorrentapi.APIError as exc:
        return "fail", f"qBittorrent devolvió un error ({type(exc).__name__})."
    return "ok", f"Conectado a qBittorrent {version}."


async def check_qbit(cfg: AppSettings) -> Result:
    if cfg.qbit is None:
        return "skipped", "qBittorrent no está configurado: las subidas no se sembrarán."
    return await asyncio.to_thread(_qbit_probe, cfg)


async def check_telegram(cfg: AppSettings) -> Result:
    t = cfg.telegram
    if not t.enabled:
        return "skipped", "Los avisos de Telegram están desactivados."
    if not t.bot_token:
        return "fail", "Faltan el token del bot."
    client = TelegramClient(t.bot_token)
    try:
        body = await client._call("getMe", {})
    except TelegramError as exc:
        return "fail", f"Telegram: {exc}"
    finally:
        await client.aclose()
    name = (body.get("result") or {}).get("username", "")
    return ("ok", f"El bot @{name} responde.") if t.chat_id else ("warn", f"El bot @{name} responde, pero falta el chat ID.")


async def check_tracker(cfg: AppSettings, name: str) -> Result:
    config = cfg.effective_tracker(name) or cfg.tracker(name)
    if config is None:
        return "fail", f"El tracker {name} no está configurado."
    tracker = Unit3dTracker(config)
    try:
        result = await tracker.check_connection()
    finally:
        await tracker.aclose()
    if not result["ok"]:
        return "fail", result["message"]
    return ("warn" if "no se pudieron confirmar" in result["message"] else "ok"), result["message"]


# ---- the whole run --------------------------------------------------------------------------------------------

async def _timed(group: str, check_id: str, name: str, check: Callable[[], Awaitable[Result]]) -> dict:
    started = time.perf_counter()
    try:
        status, message = await asyncio.wait_for(check(), TIMEOUT)
    except TimeoutError:
        status, message = "fail", f"No respondió en {TIMEOUT:g} s."
    except Exception as exc:                       # a bug in one check must not hide the others
        status, message = "fail", f"La comprobación falló ({type(exc).__name__})."
    return {"id": check_id, "group": group, "name": name, "status": status, "message": message,
            "ms": int((time.perf_counter() - started) * 1000)}


async def run_diagnostics(settings: Settings, cfg: AppSettings) -> list[dict]:
    jobs: list[Awaitable[dict]] = [
        _timed("Sistema", "ffmpeg", "ffmpeg", check_ffmpeg),
        _timed("Sistema", "mediainfo", "MediaInfo", check_mediainfo),
        _timed("Sistema", "folders", "Carpetas y espacio", lambda: check_folders(settings, cfg)),
        _timed("Servicios", "tmdb", "TMDb", lambda: check_tmdb(cfg)),
        _timed("Servicios", "qbit", "qBittorrent", lambda: check_qbit(cfg)),
        _timed("Servicios", "telegram", "Telegram", lambda: check_telegram(cfg)),
    ]
    for host in cfg.image_hosts:
        jobs.append(_timed("Servicios", f"host-{host.kind}", f"Host de imágenes: {host.kind}",
                           partial(check_image_host, host.kind, host.api_key)))
    if not cfg.image_hosts:
        jobs.append(_timed("Servicios", "hosts", "Hosts de imágenes",
                           lambda: _static("warn", "Ninguno configurado: los releases se publicarán sin capturas.")))
    for tracker in cfg.trackers:
        jobs.append(_timed("Trackers", f"tracker-{tracker.name}", tracker.name, partial(check_tracker, cfg, tracker.name)))
    if not cfg.trackers:
        jobs.append(_timed("Trackers", "trackers", "Trackers", lambda: _static("warn", "Ningún tracker configurado.")))
    return list(await asyncio.gather(*jobs))


async def _static(status: str, message: str) -> Result:
    return status, message

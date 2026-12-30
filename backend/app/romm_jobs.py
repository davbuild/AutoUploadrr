"""Putting the game of a job into RomM's library: its file goes under `roms/{platform folder}` and RomM is asked to scan.

Unlike Radarr and Sonarr, RomM only knows what is inside its library folder, so the file is linked there (a hard link when both are on the
same volume, a copy otherwise); the original stays where it is and keeps seeding.
"""

from __future__ import annotations

import asyncio
import os
import shutil
from pathlib import Path

from app import jobs
from app.romm import RommClient, RommError, platform_key
from app.settings_store import load_settings

__all__ = ["RommError", "add_job"]


def _link(src: Path, dest: Path) -> None:
    """Hard link a file, or copy when that is not possible; a folder is rebuilt file by file the same way."""
    def one(a: str, b: str) -> None:
        try:
            os.link(a, b)
        except OSError:
            shutil.copy2(a, b)

    if src.is_dir():
        shutil.copytree(src, dest, copy_function=one)
    else:
        one(str(src), str(dest))


def _follow(job_id: int, job, dest: Path) -> None:
    """The job now lives at its new place: the release (and so its torrent) is read from there."""
    release = dict(job.release or {})
    if release:
        release["path"] = str(dest)
    jobs.update_job(job_id, output_path=str(dest), release=release or None)


async def place(job_id: int, path: Path, key: str | None, *, move: bool) -> dict:
    """Put `path` (a game of the platform `key`) into RomM's library and ask it to scan. Returns where it is now."""
    config = load_settings().romm
    if config is None or not config.ready:
        raise RommError("RomM no está configurado en Ajustes")
    if not path.exists():
        raise RommError("Los archivos ya no están en su carpeta")
    library = Path(config.library_path) / "roms"
    if not library.is_dir():
        raise RommError("AutoUploadrr no ve la carpeta «roms» de la biblioteca de RomM (Ajustes → RomM)")
    client = RommClient(config)
    try:
        platforms = await client.platforms()
        found = next((p for p in platforms if key and platform_key(p) == key), None)
        folder = str((found or {}).get("fs_slug") or "").strip()
        if not folder:
            raise RommError("RomM aún no tiene esa plataforma: crea la carpeta de la plataforma dentro de «roms», escanea en RomM y vuelve a intentarlo")
        dest_dir = library / folder
        dest = dest_dir / path.name
        if dest.resolve().parent != dest_dir.resolve():
            raise RommError("Nombre de archivo no válido")
        status = "exists"
        real = path.resolve()
        if not dest.exists() and library.resolve() not in (real, *real.parents):          # already in the library (a whole system, a game of it): nothing to copy
            dest_dir.mkdir(exist_ok=True)
            if move:
                await asyncio.to_thread(shutil.move, str(path), str(dest))
            else:
                await asyncio.to_thread(_link, path, dest)
            status = "added"
        scanned = True
        try:
            await client.scan()
        except RommError:
            scanned = False                      # the token may lack the tasks.run scope: the file is in place, RomM scans on its own schedule
    finally:
        await client.aclose()
    jobs.add_event(job_id, f"{'Movido' if move and status == 'added' else 'Añadido'} a RomM: {folder}/{path.name}"
                   + ("" if scanned else " (sin escaneo: falta el permiso tasks.run)"), stage="arr")
    return {"status": status, "path": str(dest), "scanned": scanned, "link": config.url, "program": "romm", "moved": move and status == "added"}


async def add_pack(job_id: int, *, move: bool = False) -> dict:
    """Every game of a pack goes into the library folder of its own platform (never the pack's folder as one game)."""
    job = jobs.get_job(job_id)
    if job is None or not job.release or not job.output_path:
        raise RommError("El trabajo aún no ha preparado nada")
    root = Path(str(job.release.get("path") or job.output_path))
    added = 0
    failed: list[str] = []
    for item in ((job.release.get("meta") or {}).get("pack_items") or []):
        label = item.get("title") or item.get("path")
        try:
            result = await place(job_id, root / str(item.get("path") or ""), item.get("platform"), move=move)
            added += result["status"] == "added"
        except RommError as exc:
            failed.append(f"{label}: {exc}")
    if failed:
        jobs.add_event(job_id, "RomM: no se pudieron añadir " + " | ".join(failed), level="warn", stage="arr")
    return {"status": "added", "added": added, "failed": failed, "program": "romm", "link": getattr(load_settings().romm, "url", ""), "scanned": True}


async def add_job(job_id: int, *, move: bool = False) -> dict:
    """Add the game of a finished or reviewed job to RomM. With `move` the file leaves its folder for the library and the job (and its torrent)
    follow it there. Raises RommError with a message fit for the person."""
    job = jobs.get_job(job_id)
    if job is None:
        raise RommError("No existe ese trabajo")
    meta = (job.release or {}).get("meta") or {}
    if meta.get("kind") != "game" or not job.output_path:
        raise RommError("Este trabajo no es un juego")
    if meta.get("is_pack"):
        return await add_pack(job_id, move=False)
    result = await place(job_id, Path(job.output_path), meta.get("platform_key"), move=move)
    if result["moved"]:
        _follow(job_id, job, Path(result["path"]))
    return result

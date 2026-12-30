from __future__ import annotations

import asyncio
import io
import logging
import shutil
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Protocol

import httpx
from torf import Torrent

from app import igdb_memory
from app.uploader import collection
from app.uploader.games import PLATFORMS, ROMSET_REASON, GameInfo
from app.uploader.games import analyze as analyze_game
from app.uploader.games import clean_title as games_clean_title
from app.uploader.igdb import IgdbClient, IgdbError, apply_game, screenshot_urls
from app.uploader.mediainfo import detect_disc, list_videos, mediainfo_text, representative_video, stream_summary
from app.uploader.models import MediaKind, MediaMetadata, PackItem, Release, TrackerResult
from app.uploader.naming import apply_mediainfo, build_release_name, clean_title, episode_map, file_episodes, infer_pack, parse_filename
from app.uploader.packs import pack_warnings
from app.uploader.qbit import QbitConfig, seed_torrent
from app.uploader.retry import Cancelled, TrackerUnavailable, reason, retry_call
from app.uploader.screenshots import take_screenshots
from app.uploader.tmdb import TmdbClient, TmdbError, TmdbNotFound
from app.uploader.torrent import create_torrent
from app.uploader.trackers.base import Tracker

log = logging.getLogger(__name__)

ProgressFn = Callable[[str, str], None]  # (stage, message)


class ImageHost(Protocol):
    async def upload(self, image: Path) -> str:
        """Upload ``image`` and return a public URL."""


def _game_file_lines(content: Path, entries: list[str] | None, limit: int = 60) -> list[str]:
    """`name  size` per file, for the GameInfo block of the description."""
    files = [(content.name, content)] if entries is None else [(e, content / e) for e in entries]
    lines = []
    for name, path in files[:limit]:
        try:
            lines.append(f"{name}  {path.stat().st_size} bytes")
        except OSError:
            lines.append(name)
    return lines


# What only the original name says: the naming format of Radarr / Sonarr usually leaves it out of the new one.
_NAME_FLAGS = ("service", "montage", "ratio", "edition", "hybrid", "repack", "ds4k", "three_d")


def _keep_flags(renamed: MediaMetadata, original: MediaMetadata) -> MediaMetadata:
    lost = {f: getattr(original, f) for f in _NAME_FLAGS if not getattr(renamed, f) and getattr(original, f)}
    return renamed.model_copy(update=lost)


class UploadPipeline:
    """prepare → (per tracker) duplicate check → torrent → upload → seed in qBittorrent."""

    def __init__(
        self,
        *,
        work_dir: Path,
        tmdb: TmdbClient | None = None,
        igdb: IgdbClient | None = None,
        image_host: ImageHost | None = None,
        qbit: QbitConfig | None = None,
        screenshots: int = 4,
        screenshot_width: int = 350,
        tonemap: bool = True,
        optimize: bool = False,
        add_trailer: bool = False,
        progress: ProgressFn | None = None,
        rename_hook: Callable[..., Awaitable[Path | None]] | None = None,     # (path, meta, track=True)
        game_hook: Callable[..., Awaitable[Path | None]] | None = None,       # (path, game info, track=True)
        retries: int = 0,
        retry_delay: float = 15,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ):
        self.retries = retries
        self.retry_delay = retry_delay
        self._sleep = sleep
        self.cancelled = False                 # set when a cancel arrived while waiting to retry an upload
        self.work_dir = work_dir
        self.tmdb = tmdb
        self.igdb = igdb
        self.image_host = image_host
        self.qbit = qbit
        self.screenshots = screenshots
        self.screenshot_width = screenshot_width
        self.tonemap = tonemap
        self.optimize = optimize
        self.add_trailer = add_trailer
        self._progress = progress or (lambda stage, msg: log.info("[%s] %s", stage, msg))
        self._game_hook = game_hook          # may move a detected game into RomM's library; the release is built from where it ends up
        self._rename_hook = rename_hook      # may rename the file once its TMDb title is known; the release is built from the new name

    async def aclose(self) -> None:
        if self.tmdb:
            await self.tmdb.aclose()
        if self.igdb:
            await self.igdb.aclose()
        close = getattr(self.image_host, "aclose", None)
        if close:
            await close()

    async def _read_name(self, content: Path) -> MediaMetadata:
        """What the name says; a folder of episodes named just after the show is a season pack, and that must be known before the TMDb
        search and the Radarr/Sonarr step, which pick movie or series from it."""
        meta = parse_filename(content.name)
        if content.is_dir():
            meta = infer_pack(meta, [v.name for v in await asyncio.to_thread(list_videos, content)])
        return meta

    async def _match(self, meta: MediaMetadata, pick: tuple[MediaKind, int] | None) -> MediaMetadata:
        """The TMDb data: the title chosen when the job was created if there is one, otherwise the best search hit."""
        assert self.tmdb
        if pick:
            return await self.tmdb.by_id(meta, pick[0], pick[1])
        return await self.tmdb.enrich(meta)

    async def _game_entries(self, content: Path) -> list[str] | None:
        """Relative file names of a folder (capped), or None for a single file."""
        if not content.is_dir():
            return None
        def walk() -> list[str]:
            out: list[str] = []
            for p in content.rglob("*"):
                if p.is_file():
                    out.append(p.relative_to(content).as_posix())
                    if len(out) >= 400:
                        break
            return out
        return await asyncio.to_thread(walk)

    async def _prepare_game(self, content: Path, info: GameInfo, entries: list[str] | None, igdb_pick: int | None) -> Release:
        """A game: identified through IGDB, no mediainfo and no video captures (IGDB's own images take their place)."""
        key = info.platform
        year = int(info.extras["year"]) if info.extras.get("year", "").isdigit() else None
        pack = info.reason == ROMSET_REASON            # a whole system's ROMs: it is the system that is uploaded, no game to look up
        title = (PLATFORMS[key][0] if key in PLATFORMS else content.name) if pack else info.title
        meta = MediaMetadata(kind=MediaKind.GAME, title=title, year=year, platform_key=key, platform=PLATFORMS[key][0] if key in PLATFORMS else key,
                             variants=[] if pack else info.variants, release_type="Game", game_files=await asyncio.to_thread(_game_file_lines, content, entries))
        game: dict | None = None
        if self.igdb and not pack:
            try:
                remembered = None if igdb_pick else igdb_memory.recall(key, info.title)
                if igdb_pick or remembered:
                    game = await self.igdb.by_id(igdb_pick or remembered or 0)
                    self._progress("metadata", f"IGDB elegido al crear el trabajo: {igdb_pick}" if igdb_pick
                                   else f"IGDB {remembered}: confirmado antes a mano para {info.title!r}")
                else:
                    found = await self.igdb.resolve(info.title, key, year)
                    if found.confidence == "high":
                        game = found.game
                    elif found.confidence == "low":
                        self._progress("metadata", f"IGDB: «{(found.game or {}).get('name')}» se parece a {info.title!r} ({found.score:.0%}); confírmalo en la revisión")
                        # a doubtful match is only suggested, never applied: the review step decides
                    else:
                        self._progress("metadata", f"Sin coincidencia en IGDB para {info.title!r}; se continúa sin ella")
            except IgdbError as exc:
                self._progress("metadata", f"IGDB no respondió ({exc}); se continúa sin ella")
        shots: list[str] = []
        if game:
            meta = apply_game(meta, game)
            shots = screenshot_urls(game, self.screenshots)
        release = Release(path=content, meta=meta, name=build_release_name(meta), screenshot_width=self.screenshot_width)
        if shots and not self.image_host:
            self._progress("screenshots", "Sin imágenes: no hay host de imágenes configurado (o el trabajo es dry-run)")
        elif game and not shots:
            self._progress("screenshots", "Sin imágenes: " + ("las capturas están a 0 en Ajustes" if not self.screenshots else "IGDB no tiene imágenes de este juego"))
        if self.image_host and shots:
            self._progress("screenshots", f"Alojando {len(shots)} capturas de IGDB")
            release.screenshot_urls = await self._rehost(shots)
        if self.image_host and meta.poster_url:
            hosted = await self._rehost([meta.poster_url])
            if hosted:
                release.meta = release.meta.model_copy(update={"poster_url": hosted[0]})
        return release

    async def _rehost(self, urls: list[str]) -> list[str]:
        """Download each image and send it to the image host; one that fails is left out."""
        assert self.image_host
        folder = self.work_dir / "igdb"
        folder.mkdir(parents=True, exist_ok=True)
        out: list[str] = []
        async with httpx.AsyncClient(timeout=30) as http:
            for n, url in enumerate(urls, 1):
                try:
                    resp = await http.get(url)
                    resp.raise_for_status()
                    path = folder / f"img-{n:02d}.jpg"
                    path.write_bytes(resp.content)
                    out.append(await self.image_host.upload(path))
                except (httpx.HTTPError, OSError, Exception) as exc:  # noqa: BLE001 - a missing image never fails the release
                    self._progress("screenshots", f"No se pudo alojar una imagen ({type(exc).__name__})")
        return out

    async def _stage_pack(self, content: Path, title: str, placed: list[tuple[Path, PackItem]], flat: bool) -> tuple[Path, list[PackItem], list[str]]:
        """Where the pack's torrent is made from. Titles that are still inside the folder stay as they are; when some were moved out (into
        Radarr's or RomM's library, each in its own place) the pack is rebuilt in a staging folder with a link to each. Returns the root, the
        items with their path relative to it and the warnings."""
        def inside(path: Path) -> bool:
            try:
                return path.resolve().is_relative_to(content.resolve())
            except OSError:
                return False

        warnings: list[str] = []
        if all(inside(p) for p, _ in placed):
            return content, [item.model_copy(update={"path": p.resolve().relative_to(content.resolve()).as_posix()}) for p, item in placed], warnings
        mixed = len({i.platform for _, i in placed}) > 1
        links: list[tuple[Path, str]] = []
        items: list[PackItem] = []
        for path, item in placed:
            if inside(path):
                rel = path.resolve().relative_to(content.resolve()).as_posix()
            elif path.is_dir() or flat:
                rel = path.name
            else:
                rel = f"{path.parent.name}/{path.name}"          # a movie file in its library folder: it keeps that folder
            if mixed and item.platform and not inside(path):
                rel = f"{item.platform}/{rel}"
            links.append((path, rel))
            items.append(item.model_copy(update={"path": rel}))
        root = self.work_dir / "pack" / collection.safe_folder_name(title)
        copied = await asyncio.to_thread(collection.stage, links, root)
        self._progress("metadata", f"Pack montado en {root} con enlaces a cada título")
        if copied:
            warnings.append("Algún título se copió en vez de enlazarse (otro disco o volumen): el pack ocupa el doble de espacio mientras se siembra.")
        return root, items, warnings

    async def _prepare_movie_pack(self, content: Path, found: collection.Collection) -> Release:
        """Several movies in one torrent. Each is looked up and, when Radarr is set to rename and move, goes into its own folder of the library."""
        warnings: list[str] = []
        placed: list[tuple[Path, PackItem]] = []
        first: MediaMetadata | None = None
        for item in found.items:
            stem = item.stem if item.is_file() else item.name
            parsed = parse_filename(stem)
            first = first or parsed
            meta = parsed
            if self.tmdb:
                try:
                    meta = await self._match(parsed, None)
                except TmdbNotFound:
                    warnings.append(f"Sin coincidencia en TMDb: «{stem}». No se registra en Radarr.")
                except TmdbError as exc:
                    warnings.append(f"TMDb no respondió para «{stem}» ({exc}). No se registra en Radarr.")
            final = item
            if self._rename_hook and meta.tmdb_id:
                try:
                    moved = await self._rename_hook(item, meta, track=False)
                    if moved is not None and moved != item:
                        self._progress("metadata", f"{item.name} → {moved}")
                        final = moved
                except Exception as exc:  # noqa: BLE001 - one movie that cannot be placed stays where it is; the review says so
                    warnings.append(f"«{meta.title}» no se pudo renombrar o mover con Radarr ({exc}): se queda donde está.")
            placed.append((final, PackItem(path="", title=meta.title, year=meta.year, tmdb_id=meta.tmdb_id)))
        assert first is not None
        folder = parse_filename(content.name)
        title = folder.title if folder.title and folder.title != content.name else clean_title(content.name.replace(".", " "))
        root, items, more = await self._stage_pack(content, title, placed, flat=False)
        warnings += more
        videos: list[Path] = []
        for path, _ in placed:
            try:
                videos.append(await asyncio.to_thread(representative_video, path))
            except FileNotFoundError:
                continue
        if not videos:
            raise FileNotFoundError(f"No hay vídeos en {content}")
        streams = await asyncio.to_thread(stream_summary, videos[0])
        meta = apply_mediainfo(first, streams).model_copy(update={
            "title": title, "year": None, "tmdb_id": None, "imdb_id": None, "tvdb_id": None, "overview": None, "poster_url": None,
            "trailer_url": None, "release_group": folder.release_group, "season": None, "episode": None, "is_pack": True, "pack_items": items})
        release = Release(path=root, meta=meta, name=build_release_name(meta), screenshot_width=self.screenshot_width)
        release.mediainfo_text = await asyncio.to_thread(mediainfo_text, videos[0])
        release.warnings = warnings
        for warning in warnings:
            self._progress("metadata", f"Aviso: {warning}")
        if self.image_host and self.screenshots:
            self._progress("screenshots", f"Capturando {self.screenshots} fotogramas de títulos repartidos por el pack")
            shots = await asyncio.to_thread(
                lambda: collection.capture_pack(videos, self.screenshots, self.work_dir / "screens", tonemap=self.tonemap,
                                                optimize=self.optimize, on_note=lambda note: self._progress("screenshots", note)))
            release.screenshot_urls = [await self.image_host.upload(s) for s in shots]
        return release

    async def _prepare_game_pack(self, content: Path, found: collection.Collection) -> Release:
        """Several games in one torrent. Each goes into its own platform folder of RomM's library when RomM is set to move them."""
        warnings: list[str] = []
        placed: list[tuple[Path, PackItem]] = []
        infos: list[GameInfo] = []
        for item in found.items:
            info = await asyncio.to_thread(analyze_game, item, await self._game_entries(item))
            if info is None:
                continue
            final = item
            if self._game_hook:
                try:
                    moved = await self._game_hook(item, info, track=False)
                    if moved is not None and moved != item:
                        self._progress("metadata", f"{item.name} → {moved}")
                        final = moved
                except Exception as exc:  # noqa: BLE001 - one game that cannot be placed stays where it is; the review says so
                    warnings.append(f"«{info.title}» no se pudo mover a RomM ({exc}): se queda donde está.")
            year = int(info.extras["year"]) if info.extras.get("year", "").isdigit() else None
            placed.append((final, PackItem(path="", title=info.title, year=year, platform=info.platform)))
            infos.append(info)
        keys = {i.platform for _, i in placed if i.platform}
        key = next(iter(keys)) if len(keys) == 1 else None
        if len(keys) > 1:
            warnings.append(f"Hay juegos de varias plataformas ({', '.join(sorted(keys))}): elige la plataforma de la subida en la revisión.")
        elif not keys:
            warnings.append("No se pudo saber la plataforma de los juegos: elígela en la revisión.")
        title = games_clean_title(content.name)[0]
        root, items, more = await self._stage_pack(content, title, placed, flat=len(keys) <= 1)
        warnings += more
        meta = MediaMetadata(kind=MediaKind.GAME, title=title, platform_key=key, platform=PLATFORMS[key][0] if key in PLATFORMS else key,
                             variants=[], release_type="Game", is_pack=True, pack_items=items)
        release = Release(path=root, meta=meta, name=build_release_name(meta), screenshot_width=self.screenshot_width)
        release.warnings = warnings
        for warning in warnings:
            self._progress("metadata", f"Aviso: {warning}")
        if self.igdb and self.image_host and self.screenshots:
            titles, each = collection.shots_per_item(len(infos), self.screenshots)
            urls: list[str] = []
            for info in collection.spread(infos, titles):
                try:
                    year = int(info.extras["year"]) if info.extras.get("year", "").isdigit() else None
                    match = await self.igdb.resolve(info.title, info.platform, year)
                    if match.game and match.confidence == "high":
                        urls += screenshot_urls(match.game, each)
                except IgdbError:
                    continue
            if urls:
                self._progress("screenshots", f"Alojando {len(urls)} imágenes de IGDB de juegos del pack")
                release.screenshot_urls = await self._rehost(urls[: self.screenshots])
        return release

    async def prepare(self, content: Path, tmdb_pick: tuple[MediaKind, int] | None = None, igdb_pick: int | None = None) -> Release:
        self._progress("metadata", f"Analizando {content.name}")
        found = await asyncio.to_thread(collection.detect, content)
        if found is not None:
            self._progress("metadata", f"Carpeta con {len(found.items)} {'películas' if found.kind is MediaKind.MOVIE else 'juegos'}: se sube como un pack")
            return await (self._prepare_movie_pack(content, found) if found.kind is MediaKind.MOVIE else self._prepare_game_pack(content, found))
        entries = await self._game_entries(content)
        game = await asyncio.to_thread(analyze_game, content, entries)
        if game is not None:
            self._progress("metadata", f"Juego detectado ({game.reason}): {game.title}" + (f" [{game.platform}]" if game.platform else ""))
            if self._game_hook:
                moved = await self._game_hook(content, game)
                if moved is not None and moved != content:
                    self._progress("metadata", f"Archivo movido: {content} → {moved}")
                    content = moved
                    entries = await self._game_entries(content)
            return await self._prepare_game(content, game, entries, igdb_pick)
        meta = await self._read_name(content)
        original = meta                                      # what the original name said, before any rename
        if self.tmdb:
            try:
                meta = await self._match(meta, tmdb_pick)
                if tmdb_pick:
                    self._progress("metadata", f"TMDb elegido al crear el trabajo: {meta.title} ({tmdb_pick[1]})")
            except TmdbNotFound:
                # Not fatal: the release still gets prepared and the user can fix the match in review.
                self._progress("metadata", f"Sin coincidencia en TMDb para {meta.title!r}; se continúa sin ella")
        if self._rename_hook and meta.tmdb_id:
            renamed = await self._rename_hook(content, meta)
            if renamed is not None and renamed != content:
                self._progress("metadata", f"Archivo renombrado: {content.name} → {renamed.name}")
                content = renamed
                meta = await self._read_name(content)          # the release is read from the file as it is named now
                meta = _keep_flags(meta, original)
                if self.tmdb:
                    try:
                        meta = await self._match(meta, tmdb_pick)
                    except TmdbNotFound:
                        pass
        video = await asyncio.to_thread(representative_video, content)
        streams = await asyncio.to_thread(stream_summary, video)
        disc = await asyncio.to_thread(detect_disc, content)
        if disc:   # an untouched BDMV / VIDEO_TS folder is a Full Disc whatever its name says
            meta = meta.model_copy(update={"release_type": "Full Disc", "source": meta.source or disc})
        meta = apply_mediainfo(meta, streams)
        if not self.add_trailer:
            meta = meta.model_copy(update={"trailer_url": None})
        release = Release(
            path=content, meta=meta, name=build_release_name(meta), screenshot_width=self.screenshot_width
        )
        release.mediainfo_text = await asyncio.to_thread(mediainfo_text, video)
        if content.is_dir() and meta.kind is MediaKind.TV:
            release.warnings = await self._pack_warnings(content, meta)
            for warning in release.warnings:
                self._progress("metadata", f"Aviso: {warning}")
        if self.image_host and self.screenshots:
            self._progress("screenshots", f"Capturando {self.screenshots} fotogramas")
            shots = await asyncio.to_thread(
                lambda: take_screenshots(
                    video, self.work_dir / "screens", self.screenshots, tonemap=self.tonemap, optimize=self.optimize,
                    on_note=lambda note: self._progress("screenshots", note))
            )
            release.screenshot_urls = [await self.image_host.upload(s) for s in shots]
        return release

    async def _pack_warnings(self, content: Path, meta: MediaMetadata) -> list[str]:
        """Gaps in a folder of episodes. TMDb's air dates make the check exact when the title is known; without it only holes
        inside the run of numbers are reported."""
        found = episode_map([v.name for v in await asyncio.to_thread(list_videos, content)])
        aired: dict[int, int | None] = {}
        if self.tmdb and meta.tmdb_id:
            for season in list(found)[:6]:                       # a pack of dozens of seasons is not worth dozens of requests
                aired[season] = await self.tmdb.aired_episodes(meta.tmdb_id, season)
        return pack_warnings(found, aired)

    def _keep_copy(self, torrent: Path, folder: Path) -> None:
        """Copy the .torrent to the configured backup folder; a problem here must not fail the upload."""
        try:
            folder.mkdir(parents=True, exist_ok=True)
            shutil.copy2(torrent, folder / torrent.name)
            self._progress("seed", f"Copia del .torrent guardada en {folder}")
        except OSError as exc:
            self._progress("seed", f"No se pudo guardar una copia del .torrent en {folder}: {exc}")

    async def _use_trackers_copy(self, tracker: Tracker, result: TrackerResult, path: Path, own_hash: str | None) -> None:
        """Swap the generated .torrent for the tracker's own copy of it. The tracker rewrites a torrent when it receives it, which can change the
        info hash; its announce only knows its copy, so that is the one to seed (and to hand out). Nothing here may fail the upload."""
        try:
            data = await tracker.fetch_torrent(result)
            if data is None:
                self._progress("seed", f"{tracker.name}: no se pudo bajar su copia del .torrent; se usa la generada aquí (si el tracker la cambió, "
                                       f"no la reconocerá: bájala de su web)")
                return
            theirs = Torrent.read_stream(io.BytesIO(data))
            temp = path.with_name(path.name + ".tmp")
            temp.write_bytes(data)
            temp.replace(path)
            same = bool(own_hash) and theirs.infohash == own_hash
            self._progress("seed", f"{tracker.name}: se usa la copia del .torrent del tracker" + ("" if same else " (su hash difiere del generado: lo reescribió)"))
        except Exception as exc:  # noqa: BLE001 - a bad copy only means the generated one is used
            log.warning("Could not fetch the torrent of %s: %s", tracker.name, exc)
            self._progress("seed", f"{tracker.name}: no se pudo usar su copia del .torrent ({type(exc).__name__}); se usa la generada")

    async def publish(
        self, release: Release, trackers: list[Tracker], *, anonymous: bool = False, dry_run: bool = False, series_mode: str = "auto"
    ) -> list[TrackerResult]:
        results: list[TrackerResult] = []
        seasons = await self._split_releases(release, series_mode)
        for tracker in trackers:
            try:
                if seasons:
                    results.append(await self._publish_parts(seasons, tracker, anonymous, dry_run))
                else:
                    results.append(await self._publish_one(release, tracker, anonymous, dry_run))
            except Cancelled:
                self.cancelled = True
                results.append(TrackerResult(tracker=tracker.name, ok=False, error="cancelado"))
                break
        return results

    async def _split_releases(self, release: Release, mode: str) -> list[tuple[Release, list[Path], str]] | None:
        """How a folder of episodes goes up: (release, its files, label) for each torrent, or None for a single one.
        "pack": everything in one torrent. "seasons": one per season. "episodes": one per file. "auto" (the default): one per season
        when the folder holds several, else a single pack. A movie, a single file or a mode that gives one part is None."""
        if mode == "pack" or not release.path.is_dir() or release.meta.kind is not MediaKind.TV:
            return None
        groups: dict[tuple[int, ...], tuple[int, list[int], list[Path]]] = {}
        for video in await asyncio.to_thread(list_videos, release.path):
            found = file_episodes(video.name)
            if not found:
                if mode == "episodes":
                    self._progress("upload", f"Aviso: {video.name} no indica temporada y episodio; no se sube suelto")
                continue
            season, eps = found
            key = (season, *eps) if mode == "episodes" else (season,)
            groups.setdefault(key, (season, eps, []))[2].append(video)
        if len(groups) < 2 and not (mode == "episodes" and groups):
            return None
        parts = []
        for season, eps, files in sorted(groups.values(), key=lambda g: (g[0], g[1])):
            if mode == "episodes":
                update = {"season": season, "season_end": None, "episode": eps[0], "episodes": eps if len(eps) > 1 else [], "complete_series": False}
                label = f"episodio S{season:02d}E{eps[0]:02d}"
            else:
                update = {"season": season, "season_end": None, "episode": None, "episodes": [], "complete_series": False}
                label = f"temporada {season}"
            meta = release.meta.model_copy(update=update)
            first = min(files, key=lambda v: (file_episodes(v.name) or (0, [0]))[1][0])
            info = await asyncio.to_thread(mediainfo_text, first)
            parts.append((release.model_copy(update={"meta": meta, "name": build_release_name(meta), "mediainfo_text": info}), files, label))
        return parts

    async def _publish_parts(self, parts: list[tuple[Release, list[Path], str]], tracker: Tracker, anonymous: bool, dry_run: bool) -> TrackerResult:
        """One tracker, every part (season or episode). A part the tracker already has is skipped, so a retry only redoes what failed; the
        tracker is OK when every part is on it and at least one went up now."""
        uploaded: list[TrackerResult] = []
        have: list[str] = []
        failed: list[str] = []
        for rel, files, label in parts:
            self._progress("upload", f"{tracker.name}: {label} ({len(files)} archivos)")
            result = await self._publish_one(rel, tracker, anonymous, dry_run, only=files)
            if result.ok:
                uploaded.append(result)
            elif (result.error or "").startswith("duplicado:"):
                have.append(label)
                self._progress("duplicates", f"{tracker.name}: {label} ya está en el tracker; se omite")
            else:
                failed.append(f"{label}: {result.error}")
        if failed:
            return TrackerResult(tracker=tracker.name, ok=False, error="; ".join(failed))
        if not uploaded:
            return TrackerResult(tracker=tracker.name, ok=False, error=f"duplicado: ya están en el tracker todas las partes ({', '.join(have)})")
        return TrackerResult(tracker=tracker.name, ok=True, url=" ".join(u.url for u in uploaded if u.url) or None,
                             torrent_id=uploaded[0].torrent_id, error=uploaded[0].error)

    async def _retrying(self, tracker: Tracker, what: str, call, *, idempotent: bool, verify=None):
        def wait(exc: BaseException, attempt: int, seconds: float) -> None:
            self._progress(
                "retry", f"{tracker.name}: {what} falló ({reason(exc)}). Reintento {attempt}/{self.retries} en {seconds:g} s")
        return await retry_call(call, retries=self.retries, delay=self.retry_delay, idempotent=idempotent,
                                verify=verify, on_wait=wait, sleep=self._sleep)

    async def _already_there(self, tracker: Tracker, release: Release) -> TrackerResult | None:
        """After an upload that may or may not have gone through: is the release on the tracker now?"""
        url = await tracker.find_duplicate(release)
        if not url:
            return None
        self._progress("upload", f"{tracker.name}: la subida parecía fallar, pero el release ya está en el tracker")
        return TrackerResult(tracker=tracker.name, ok=True, url=url)

    async def _publish_one(
        self, release: Release, tracker: Tracker, anonymous: bool, dry_run: bool, only: list[Path] | None = None
    ) -> TrackerResult:
        try:
            self._progress("duplicates", f"Comprobando duplicados en {tracker.name}")
            dupe = await self._retrying(tracker, "la comprobación de duplicados", lambda: tracker.find_duplicate(release), idempotent=True)
            if dupe:
                return TrackerResult(tracker=tracker.name, ok=False, error=f"duplicado: {dupe}")

            self._progress("torrent", f"Creando el .torrent para {tracker.name}")
            if only is None and release.path.is_dir() and release.meta.kind is MediaKind.TV:
                only = await asyncio.to_thread(list_videos, release.path)    # a pack is its episodes, nothing else of the folder
            torrent_path = self.work_dir / "torrents" / f"{release.name}.{tracker.name}.torrent"
            path, info_hash = await asyncio.to_thread(
                create_torrent,
                release.path, tracker.announce_url(), torrent_path,
                source_tag=tracker.source_tag(),
                only=only,
            )
            per_tracker = release.model_copy(update={"torrent_path": path, "info_hash": info_hash})

            if dry_run:
                return TrackerResult(tracker=tracker.name, ok=True, error="prueba (dry-run): no se subió")

            self._progress("upload", f"Subiendo a {tracker.name}")
            try:
                result = await self._retrying(
                    tracker, "la subida", lambda: tracker.upload(per_tracker, anonymous=anonymous), idempotent=False,
                    verify=lambda: self._already_there(tracker, per_tracker),
                )
            except TrackerUnavailable as exc:
                return TrackerResult(tracker=tracker.name, ok=False, error=str(exc))
            if result.ok:
                await self._use_trackers_copy(tracker, result, path, per_tracker.info_hash)
            if result.ok and self.qbit:
                self._progress("seed", f"Sembrando en qBittorrent el torrent de {tracker.name}")
                tagged = self.qbit.model_copy(update={"tags": [*self.qbit.tags, tracker.name]})  # tag by tracker
                for warning in await asyncio.to_thread(seed_torrent, tagged, path, release.path.parent):
                    self._progress("seed", f"Aviso: {warning}")
                if self.qbit.torrent_storage_dir:
                    self._keep_copy(path, Path(self.qbit.torrent_storage_dir))
            return result
        except Cancelled:
            raise
        except Exception as exc:  # one tracker failing must not stop the others
            log.exception("Upload to %s failed", tracker.name)
            return TrackerResult(tracker=tracker.name, ok=False, error=f"{type(exc).__name__}: {exc}")

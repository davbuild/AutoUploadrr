"""Packs of several movies or several games in one folder: finding the titles, staging them for one torrent, describing the pack.

A series folder is a pack of episodes and is handled by `packs.py`; this is for a folder that holds *different* titles. Each title keeps its own
place in Radarr's / RomM's library: the pack is only what goes into the torrent, so when the titles were moved out of the folder the torrent is
built from a staging folder of links to them.
"""

from __future__ import annotations

import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

from app.uploader.games import analyze as analyze_game
from app.uploader.games import is_game_folder
from app.uploader.mediainfo import VIDEO_EXTENSIONS, list_videos
from app.uploader.models import MediaKind, PackItem, Release
from app.uploader.naming import clean_title, file_episodes, parse_filename

MIN_ITEMS = 2
MAX_ITEMS = 500
MAX_TREE_LINES = 400            # lines of the file tree in the description; the rest is counted
MAX_SHOWN = 80                 # titles written in the description; the rest are counted

# Folders and files that sit beside a movie without being one.
_EXTRA = re.compile(r"(?i)^(?:samples?|extras?|featurettes?|trailers?|behind the scenes|bonus|deleted scenes|interviews?|scenes|shorts|"
                    r"subs?|subtitles?|proof|screens?|screenshots?|artwork|covers?|@eadir|\.[^.]*)$")
_EXTRA_FILE = re.compile(r"(?i)(?:^|[\W_])(?:sample|trailer|proof)(?:[\W_]|$)")


@dataclass(frozen=True)
class Collection:
    kind: MediaKind                 # MOVIE or GAME
    items: list[Path]               # direct children of the folder, each one a title


def _movie_item(child: Path) -> bool:
    if _EXTRA.match(child.name):
        return False
    if child.is_file():
        return child.suffix.lower() in VIDEO_EXTENSIONS and not _EXTRA_FILE.search(child.stem)
    if not child.is_dir():
        return False
    try:
        return bool(list_videos(child))
    except OSError:
        return False


def _movie_collection(folder: Path, children: list[Path]) -> list[Path]:
    """The movies of a folder: two or more children that are different titles and that are not episodes of a series."""
    items = [c for c in children if _movie_item(c)]
    if len(items) < MIN_ITEMS:
        return []
    names = [c.stem if c.is_file() else c.name for c in items]
    if sum(1 for n in names if file_episodes(n)) * 2 >= len(names):
        return []                                           # episodes: that is a series, not a pack of movies
    titles = {clean_title(parse_filename(n).title).lower() for n in names}
    return items if len(titles) >= MIN_ITEMS else []


def _entries(path: Path) -> list[str] | None:
    if not path.is_dir():
        return None
    out: list[str] = []
    for p in path.rglob("*"):
        if p.is_file():
            out.append(p.relative_to(path).as_posix())
            if len(out) >= 400:
                break
    return out


def _game_collection(folder: Path, children: list[Path]) -> list[Path]:
    """The games of a folder: two or more children that are games. A folder that is itself one game (a disc, a PSN package) is not a pack."""
    whole = is_game_folder(_entries(folder) or [])
    if whole is not None and "ROM set" not in whole:
        return []
    items = [c for c in children if analyze_game(c, _entries(c)) is not None]
    return items if len(items) >= MIN_ITEMS else []


def detect(path: Path) -> Collection | None:
    """The movies or games of `path` when it is a folder of several, else None. Reads one level: the folder's own children."""
    if not path.is_dir():
        return None
    try:
        children = sorted((c for c in path.iterdir() if not c.name.startswith(".")), key=lambda c: c.name.lower())[:MAX_ITEMS * 2]
    except OSError:
        return None
    games = _game_collection(path, children)
    if games:
        return Collection(MediaKind.GAME, games[:MAX_ITEMS])
    movies = _movie_collection(path, children)
    if movies:
        return Collection(MediaKind.MOVIE, movies[:MAX_ITEMS])
    return None


def spread(items: list, count: int) -> list:
    """`count` items spread evenly through the list (all of them when there are fewer)."""
    if count <= 0 or not items:
        return []
    if len(items) <= count:
        return list(items)
    step = len(items) / count
    return [items[int(i * step + step / 2)] for i in range(count)]


def shots_per_item(items: int, count: int) -> tuple[int, int]:
    """(how many titles to take pictures of, how many pictures of each): one each while there are enough titles, else spread the rest."""
    titles = min(items, count)
    return titles, max(1, count // max(titles, 1))


def capture_pack(videos: list[Path], count: int, folder: Path, *, randomize: bool = False, tonemap: bool = True, optimize: bool = False,
                 on_note=None) -> list[Path]:
    """Pictures for a pack: from titles spread through it, one each while there are enough titles. A title whose video cannot be read is left out."""
    from app.uploader.screenshots import ScreenshotError, take_screenshots
    titles, each = shots_per_item(len(videos), count)
    out: list[Path] = []
    for n, video in enumerate(spread(videos, titles)):
        try:
            out += take_screenshots(video, folder / f"{n:02d}", each, randomize=randomize, tonemap=tonemap, optimize=optimize, on_note=on_note)
        except ScreenshotError as exc:
            if on_note:
                on_note(f"{video.name}: {exc}")
    return out[:count]


def _link(src: Path, dest: Path) -> bool:
    """Hard link a file or a folder (file by file), copy when that is not possible. True when it was a copy."""
    copied = False

    def one(a: str, b: str) -> None:
        nonlocal copied
        try:
            os.link(a, b)
        except OSError:
            copied = True
            shutil.copy2(a, b)

    dest.parent.mkdir(parents=True, exist_ok=True)
    if src.is_dir():
        shutil.copytree(src, dest, copy_function=one)
    else:
        one(str(src), str(dest))
    return copied


def stage(items: list[tuple[Path, str]], folder: Path) -> bool:
    """Rebuild `folder` with a link to each item, each under its relative name. The folder is the one the torrent is made from. True when
    some item had to be copied (another volume): it takes the space twice."""
    if folder.exists():
        shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True, exist_ok=True)
    copied = False
    for src, rel in items:
        dest = folder / rel
        if dest.exists():
            continue
        copied = _link(src, dest) or copied
    return copied


def safe_folder_name(title: str) -> str:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", title).strip(" .") or "pack"
    return name[:120]


def item_label(item: PackItem) -> str:
    """How a title is written in a list: `Title (2020)`."""
    base = item.title or clean_title(parse_filename(Path(item.path).stem if Path(item.path).suffix.lower() in VIDEO_EXTENSIONS else Path(item.path).name).title)
    return f"{base} ({item.year})" if item.year else base


def _size(n: int) -> str:
    value = float(n)
    for unit in ("B", "KiB", "MiB", "GiB"):
        if value < 1024:
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.2f} TiB"


def file_tree(root: Path, limit: int = MAX_TREE_LINES) -> str:
    """Every file of the pack drawn as a tree (`├──`, `└──`) with its size; folders first. Beyond `limit` lines the rest is counted."""
    lines = [root.name + "/"]
    total = 0

    def walk(folder: Path, prefix: str) -> None:
        nonlocal total
        try:
            entries = sorted(folder.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
        except OSError:
            return
        for pos, entry in enumerate(entries):
            last = pos == len(entries) - 1
            branch = "└── " if last else "├── "
            if entry.is_dir():
                total += 1
                if len(lines) < limit:
                    lines.append(f"{prefix}{branch}{entry.name}/")
                walk(entry, prefix + ("    " if last else "│   "))
                continue
            total += 1
            if len(lines) < limit:
                try:
                    lines.append(f"{prefix}{branch}{entry.name}  [{_size(entry.stat().st_size)}]")
                except OSError:
                    lines.append(f"{prefix}{branch}{entry.name}")

    walk(root, "")
    hidden = total - (len(lines) - 1)
    if hidden > 0:
        lines.append(f"… y {hidden} más")
    return chr(10).join(lines)


def pack_description(release: Release) -> str:
    """The pack's text: its title, what it is (the person's own words when they wrote some), the titles it holds, and the pictures."""
    meta = release.meta
    nl = chr(10)
    blocks: list[str] = []
    if meta.poster_url:
        blocks.append(f"[center][img=400]{meta.poster_url}[/img][/center]")
    blocks.append(f"[center][b]{meta.title}[/b][/center]")
    count = len(meta.pack_items)
    noun = "películas" if meta.kind is MediaKind.MOVIE else "juegos"
    facts = [f"{count} {noun}"]
    if meta.kind is MediaKind.GAME and meta.platform:
        facts.append(meta.platform)
    if meta.resolution and meta.kind is MediaKind.MOVIE:
        facts.append(meta.resolution)
    blocks.append("[center]" + " · ".join(facts) + "[/center]")
    if meta.overview:
        blocks.append(f"[quote]{meta.overview.strip()}[/quote]")
    if meta.pack_items:
        shown = [item_label(i) for i in meta.pack_items[:MAX_SHOWN]]
        extra = count - len(shown)
        lines = nl.join(f"{n}. {label}" for n, label in enumerate(shown, 1)) + (f"{nl}… y {extra} más" if extra > 0 else "")
        blocks.append(f"[spoiler=Contenido]{lines}[/spoiler]")
    if release.path.is_dir():
        blocks.append(f"[spoiler=Árbol de archivos][code]{file_tree(release.path)}[/code][/spoiler]")
    if release.screenshot_urls:
        width = release.screenshot_width
        body = nl.join(f"[url={u}][img={width}]{u}[/img][/url]" for u in release.screenshot_urls)
        blocks.append(f"[center]{nl}{body}{nl}[/center]")
    return (nl + nl).join(blocks)

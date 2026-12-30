"""BBCode description shown on the tracker page: a base plus a per-tracker signature.

The base is, in order of precedence: the text written for that one tracker, the text written for all of them,
or a generated one: the tracker's template, else the global template, else the built-in layout.
"""

from __future__ import annotations

import re

from app.uploader.collection import pack_description
from app.uploader.models import Release

NL = chr(10)
MAX_DESCRIPTION = 20_000
MAX_TEMPLATE = 10_000

_PLACEHOLDER = re.compile(r"\{(\w+)\}")
_BLANKS = re.compile(r"\n{3,}")
_YOUTUBE_ID = re.compile(r"(?:youtu\.be/|youtube\.com/(?:watch\?(?:.*&)?v=|embed/|shorts/))([\w-]{6,15})")

# name -> what it means, shown in Settings so nobody has to guess.
PLACEHOLDERS: dict[str, str] = {
    "title": "título", "year": "año", "name": "nombre final del release", "overview": "sinopsis de TMDb",
    "tagline": "(vacío si no hay)", "trailer": "vídeo de YouTube del tráiler, centrado",
    "movie_trailer": "el tráiler, solo en películas (vacío en series)", "screenshots": "bloque de capturas centradas",
    "poster": "carátula centrada", "poster_url": "dirección de la carátula",
    "resolution": "resolución", "source": "fuente", "release_type": "tipo en el tracker", "video_codec": "códec de vídeo",
    "audio_codec": "códec de audio", "audio_channels": "canales de audio", "group": "grupo",
    "season": "temporada", "episode": "episodio", "tmdb_id": "id de TMDb", "tmdb_url": "enlace a TMDb",
    "imdb_id": "id de IMDb", "imdb_url": "enlace a IMDb",
    "igdb_id": "id de IGDB (juegos)", "igdb_url": "enlace a IGDB (juegos)", "platform": "plataforma (juegos)",
    "genres": "géneros (juegos)", "companies": "estudios (juegos)",
}


def unknown_placeholders(template: str) -> list[str]:
    """Names between braces that the template engine does not know, in order and without repeats."""
    return list(dict.fromkeys(n for n in _PLACEHOLDER.findall(template) if n not in PLACEHOLDERS))


def trailer_block(url: str | None) -> str:
    """The trailer as trackers show it: the YouTube video centred. A link that is not a YouTube address stays a plain link."""
    if not url:
        return ""
    found = _YOUTUBE_ID.search(url)
    return f"[center][youtube]{found.group(1)}[/youtube][/center]" if found else f"[center][url={url}][b]Trailer[/b][/url][/center]"


def screenshots_block(release: Release, width: int = 0, link: bool = True) -> str:
    """The captures, centred: each one linking to the full image (``link``) or just shown, at ``width`` (0 = the release's own)."""
    if not release.screenshot_urls:
        return ""
    width = width or release.screenshot_width
    body = "\n".join(f"[url={u}][img={width}]{u}[/img][/url]" if link else f"[img={width}]{u}[/img]" for u in release.screenshot_urls)
    return f"[center]\n{body}\n[/center]"


def _values(release: Release, width: int = 0, link: bool = True) -> dict[str, str]:
    meta = release.meta
    kind = "movie" if meta.kind.value == "movie" else "tv"
    shots = screenshots_block(release, width, link)
    return {
        "title": meta.title, "year": str(meta.year or ""), "name": release.name, "overview": (meta.overview or "").strip(),
        "tagline": "", "trailer": trailer_block(meta.trailer_url),
        "movie_trailer": trailer_block(meta.trailer_url) if meta.kind.value == "movie" else "",
        "screenshots": shots, "poster": f"[center][img=300]{meta.poster_url}[/img][/center]" if meta.poster_url else "",
        "poster_url": meta.poster_url or "", "resolution": meta.resolution or "", "source": meta.source or "",
        "release_type": meta.release_type or "", "video_codec": meta.video_codec or "", "audio_codec": meta.audio_codec or "",
        "audio_channels": meta.audio_channels or "", "group": meta.release_group or "", "season": str(meta.season or ""),
        "episode": str(meta.episode or ""), "tmdb_id": str(meta.tmdb_id or ""),
        "tmdb_url": f"https://www.themoviedb.org/{kind}/{meta.tmdb_id}" if meta.tmdb_id else "",
        "imdb_id": f"tt{meta.imdb_id:07d}" if meta.imdb_id else "",
        "imdb_url": f"https://www.imdb.com/title/tt{meta.imdb_id:07d}/" if meta.imdb_id else "",
        "igdb_id": str(meta.igdb_id or ""), "igdb_url": f"https://www.igdb.com/games/{meta.igdb_slug}" if meta.igdb_slug else "",
        "platform": meta.platform or "", "genres": ", ".join(meta.genres), "companies": ", ".join(meta.companies),
    }


def render_template(template: str, release: Release, width: int = 0, link: bool = True) -> str:
    """Fill a template. Only known {names} are replaced (nothing else is evaluated); unknown ones stay as typed, and the
    gaps left by empty values are closed so a missing trailer does not leave a hole."""
    values = _values(release, width, link)
    text = _PLACEHOLDER.sub(lambda m: values.get(m.group(1), m.group(0)), template)
    text = "\n".join(line.rstrip() for line in text.splitlines())
    return _BLANKS.sub("\n\n", text).strip()


def game_description(release: Release) -> str:
    """The game block, as Singularity writes it: cover, title, facts, genres, synopsis, trailer, screenshots, a GameInfo
    spoiler with the files and the IGDB link."""
    meta = release.meta
    blocks: list[str] = []
    if meta.poster_url:
        blocks.append(f"[center][img=400]{meta.poster_url}[/img][/center]")
    blocks.append(f"[center][b]{meta.title}[/b][/center]")
    facts = [f"[b]Plataforma:[/b] {meta.platform}" if meta.platform else "", f"[b]Año:[/b] {meta.year}" if meta.year else "",
             f"[b]Estudio:[/b] {', '.join(meta.companies)}" if meta.companies else ""]
    facts = [f for f in facts if f]
    if facts:
        blocks.append("[center]" + " · ".join(facts) + "[/center]")
    if meta.genres:
        blocks.append(f"[center][i]{', '.join(meta.genres[:8])}[/i][/center]")
    if meta.overview:
        blocks.append(f"[quote]{meta.overview.strip()}[/quote]")
    if meta.trailer_url:
        blocks.append(trailer_block(meta.trailer_url))
    if release.screenshot_urls:
        width = release.screenshot_width
        shots = NL.join(f"[url={u}][img={width}]{u}[/img][/url]" for u in release.screenshot_urls)
        blocks.append(f"[center]{NL}{shots}{NL}[/center]")
    if meta.game_files:
        blocks.append("[spoiler=GameInfo][code]" + NL.join(meta.game_files) + "[/code][/spoiler]")
    if meta.igdb_slug:
        blocks.append(f"[center][url=https://www.igdb.com/games/{meta.igdb_slug}]IGDB[/url][/center]")
    return (NL + NL).join(blocks)


def default_description(release: Release, template: str = "", width: int = 0, link: bool = True) -> str:
    """The generated text: the template filled in, or by default the synopsis, an optional trailer link and a centred block of
    screenshots linking to the full image."""
    if release.meta.is_pack:                       # a pack of movies or games has its own layout
        return pack_description(release)
    if template.strip():
        return render_template(template, release, width, link)
    if release.meta.kind.value == "game":
        return game_description(release)
    blocks: list[str] = []
    if release.meta.overview:
        blocks.append(release.meta.overview.strip())
    if release.meta.trailer_url:
        blocks.append(trailer_block(release.meta.trailer_url))
    if release.screenshot_urls:
        blocks.append(screenshots_block(release, width, link))
    return "\n\n".join(blocks)


def base_description(release: Release, tracker: str | None = None, template: str = "", width: int = 0, link: bool = True) -> str:
    """The editable part for ``tracker`` (or the shared one when no tracker is given)."""
    if tracker is not None and tracker in release.description_overrides:
        return release.description_overrides[tracker]
    return release.description if release.description is not None else default_description(release, template, width, link)


def final_description(release: Release, signature: str = "", tracker: str | None = None, template: str = "", width: int = 0, link: bool = True) -> str:
    parts = [p for p in (base_description(release, tracker, template, width, link).strip(), signature.strip()) if p]
    return "\n\n".join(parts)

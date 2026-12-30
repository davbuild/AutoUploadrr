from __future__ import annotations

import re
import unicodedata

from guessit import guessit

from app.uploader.models import AudioTrack, MediaKind, MediaMetadata

_ILLEGAL = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_SPACES = re.compile(r"\s+")


# Words that YouTube-style titles add around the real name ("Big Buck Bunny | Película Completa"). On their own they are also
# ordinary title words ("Free Guy", "La película de Ana"), so they only come out of a title that carries one of the unmistakable
# phrases below, or as a separate part made of nothing else ("Some Movie - HD").
_NOISE = re.compile(
    r"\b(pel[ií]culas?|completa|completo|full\s*movie|full\s*hd|hd|4k|1080p|720p|official|oficial|"
    r"en\s+espa[nñ]ol|espa[nñ]ol|latino|subtitulad[ao]|gratis|free)\b",
    re.IGNORECASE,
)
_YOUTUBE = re.compile(r"\b(pel[ií]culas?\s+complet[ao]s?|full\s*movie|full\s*hd|en\s+espa[nñ]ol\s+latino)\b", re.IGNORECASE)
_DASH = re.compile(r"\s+[-–—]\s+")
_EDGES = " -–—_.,:"
_YEAR_GROUP = re.compile(r"[\[(]\s*(?:19|20)\d{2}\s*[\])]")
_BRACKETS = re.compile(r"[\[(][^\])]*[\])]")


def clean_title(raw: str) -> str:
    """A search-friendly title: NFKC-normalised, channel/noise words and bracket groups removed."""
    normalised = unicodedata.normalize("NFKC", raw)
    for segment in re.split(r"\s*\|\s*", normalised):  # first segment that survives cleaning wins
        text = _BRACKETS.sub(lambda m: m.group(0) if _YEAR_GROUP.fullmatch(m.group(0)) else " ", segment)
        if _YOUTUBE.search(normalised):
            text = _NOISE.sub(" ", text)
        parts = _DASH.split(text)
        kept = [part for part in parts if _NOISE.sub(" ", part).strip(_EDGES)]
        if len(kept) < len(parts):
            text = " - ".join(kept)
        text = _SPACES.sub(" ", text).strip(_EDGES)
        if text:
            return text
    return raw.strip()


def title_candidates(title: str) -> list[str]:
    """Queries to try in order: the cleaned title, then it without a ' - ' / ': ' subtitle."""
    cleaned = clean_title(title)
    candidates = [cleaned]
    head = re.split(r"\s*(?::|\s[-–—]\s)\s*", cleaned, maxsplit=1)[0].strip()
    if len(head) >= 3 and head != cleaned:
        candidates.append(head)
    if title.strip() not in candidates:
        candidates.append(title.strip())
    return candidates


def parse_filename(filename: str) -> MediaMetadata:
    """Derive metadata from a release filename or folder name."""
    g = guessit(filename)
    is_tv = g.get("type") == "episode"
    seasons = _ints(g.get("season")) if is_tv else []
    episodes = _ints(g.get("episode")) if is_tv else []
    other = g.get("other")
    complete = is_tv and not seasons and "Complete" in (other if isinstance(other, list) else [other])
    source = _normalise_source(g.get("source"), other)
    return MediaMetadata(
        release_type=derive_release_type(source, filename, other),
        kind=MediaKind.TV if is_tv else MediaKind.MOVIE,
        title=clean_title(str(g.get("title", filename))),
        year=g.get("year"),
        season=seasons[0] if seasons else None,
        season_end=seasons[-1] if len(seasons) > 1 else None,
        episode=episodes[0] if episodes else None,
        episodes=episodes if len(episodes) > 1 else [],
        complete_series=complete,
        resolution=g.get("screen_size"),
        source=source,
        video_codec=_normalise_video(g.get("video_codec")),
        audio_codec=g.get("audio_codec") if isinstance(g.get("audio_codec"), str) else None,
        release_group=g.get("release_group"),
        **release_flags(filename, g),
    )


# Streaming services as they are written in release names; the key is what NOBS puts in the name.
_SERVICES = ("NF", "AMZN", "DSNP", "ATVP", "MAX", "HMAX", "SKY", "HULU", "PMTP", "PCOK", "MVMS", "SHO", "STAN", "CRAV", "RTVE", "ATRESPLAYER", "A3P", "DSCP", "ITVX", "iP", "VIKI", "FUNI", "CR", "MUBI", "BCORE", "APTV", "VMEO", "YT")
_SERVICE_NAMES = {"netflix": "NF", "amazon prime": "AMZN", "amazon": "AMZN", "disney+": "DSNP", "apple tv+": "ATVP", "hbo max": "MAX", "max": "MAX",
                  "sky": "SKY", "hulu": "HULU", "paramount+": "PMTP", "peacock": "PCOK", "movistar+": "MVMS", "crunchyroll": "CR", "youtube": "YT"}
_SERVICE_TOKEN = re.compile(r"(?<![A-Za-z0-9])(" + "|".join(re.escape(x) for x in _SERVICES) + r")(?![A-Za-z0-9])")
_MONTAGES = (("Director's Cut", r"director'?s?[ ._-]?cut"), ("Extended", r"extended"), ("Special Edition", r"special[ ._-]edition"),
             ("Unrated", r"unrated"), ("Uncut", r"uncut"))
_EDITIONS = (("Remastered", r"remaster(?:ed)?"), ("4K Remaster", r"4k[ ._-]?remaster(?:ed)?"), ("Criterion Collection", r"criterion(?:[ ._-]collection)?"),
             ("Limited", r"limited"))
_RATIOS = (("IMAX", r"imax"), ("Open Matte", r"open[ ._-]?matte"))
_REPACK = re.compile(r"(?<![A-Za-z0-9])(REPACK\d?|PROPER\d?|RERIP\d?)(?![A-Za-z0-9])", re.IGNORECASE)


def _first(options: tuple[tuple[str, str], ...], text: str) -> str | None:
    for label, pattern in options:
        if re.search(rf"(?<![A-Za-z0-9]){pattern}(?![A-Za-z0-9])", text, re.IGNORECASE):
            return label
    return None


def release_flags(filename: str, g: dict | None = None) -> dict:
    """Streaming service, cut, ratio, edition, Hybrid, REPACK, DS4K and 3D as the file name says them."""
    token = _SERVICE_TOKEN.search(filename)
    service = token.group(1) if token else None
    if not service and g:
        raw = g.get("streaming_service")
        name = raw[0] if isinstance(raw, list) and raw else raw
        service = _SERVICE_NAMES.get(str(name).lower()) if name else None
    repack = _REPACK.search(filename)
    return {
        "service": service, "montage": _first(_MONTAGES, filename), "ratio": _first(_RATIOS, filename), "edition": _first(_EDITIONS, filename),
        "hybrid": bool(re.search(r"(?<![A-Za-z0-9])hybrid(?![A-Za-z0-9])", filename, re.IGNORECASE)),
        "repack": (repack.group(1).upper() if repack and repack.group(1).upper() != "RERIP" else repack.group(1).replace("RERIP", "RERip")) if repack else None,
        "ds4k": bool(re.search(r"(?<![A-Za-z0-9])DS4K(?![A-Za-z0-9])", filename, re.IGNORECASE)),
        "three_d": bool(re.search(r"(?<![A-Za-z0-9])3D(?![A-Za-z0-9])", filename)),
    }


def _ints(value: object) -> list[int]:
    """guessit answers a number, a list of numbers or nothing; always give back a sorted list."""
    if isinstance(value, int) and not isinstance(value, bool):
        return [value]
    if isinstance(value, list):
        return sorted({v for v in value if isinstance(v, int) and not isinstance(v, bool)})
    return []


def episodes_in(filenames: list[str]) -> list[tuple[int, int]]:
    """(season, episode) of every file name that names a single episode, in file order."""
    found = []
    for name in filenames:
        g = guessit(name)
        season, episode = _ints(g.get("season")), _ints(g.get("episode"))
        if g.get("type") == "episode" and season and episode:
            found.append((season[0], episode[0]))
    return found


def file_episodes(filename: str) -> tuple[int, list[int]] | None:
    """(season, episodes) when the file name holds episodes of exactly one season (S01E01E02 -> (1, [1, 2])); None otherwise."""
    g = guessit(filename)
    seasons, episodes = _ints(g.get("season")), _ints(g.get("episode"))
    if g.get("type") == "episode" and len(seasons) == 1 and episodes:
        return seasons[0], episodes
    return None


def episode_map(filenames: list[str]) -> dict[int, list[int]]:
    """season -> every episode number found in the file names, counting files that hold several (S01E01E02)."""
    found: dict[int, set[int]] = {}
    for name in filenames:
        g = guessit(name)
        if g.get("type") != "episode":
            continue
        seasons, episodes = _ints(g.get("season")), _ints(g.get("episode"))
        if len(seasons) == 1 and episodes:
            found.setdefault(seasons[0], set()).update(episodes)
    return {season: sorted(numbers) for season, numbers in sorted(found.items())}


def infer_pack(meta: MediaMetadata, filenames: list[str]) -> MediaMetadata:
    """A folder named just "Show Name" that holds several episodes is a season pack; of several seasons, a multi-season one
    (the pipeline then uploads each season on its own)."""
    if meta.season is not None or meta.complete_series:
        return meta
    episodes = episodes_in(filenames)
    seasons = {s for s, _ in episodes}
    if len(episodes) >= 2 and len(seasons) == 1:
        return meta.model_copy(update={"kind": MediaKind.TV, "season": seasons.pop(), "episode": None, "episodes": []})
    if len(seasons) > 1:
        return meta.model_copy(update={"kind": MediaKind.TV, "season": min(seasons), "season_end": max(seasons), "episode": None, "episodes": []})
    return meta


def tv_tag(meta: MediaMetadata) -> str | None:
    """S01E05, S01E01E02, S01E01-E03, S01 (season pack), S01-S03 or Complete.Series."""
    if meta.season is None:
        return "Complete.Series" if meta.complete_series else None
    tag = f"S{meta.season:02d}"
    if meta.season_end and meta.season_end != meta.season:
        return f"{tag}-S{meta.season_end:02d}"
    episodes = meta.episodes or ([meta.episode] if meta.episode is not None else [])
    if not episodes:
        return tag
    if len(episodes) >= 3 and episodes == list(range(episodes[0], episodes[-1] + 1)):
        return f"{tag}E{episodes[0]:02d}-E{episodes[-1]:02d}"
    return tag + "".join(f"E{e:02d}" for e in episodes)


def describe_scope(meta: MediaMetadata) -> str:
    """What the release contains, in words, for the review screen."""
    if meta.kind is not MediaKind.TV:
        return "Película"
    if meta.complete_series and meta.season is None:
        return "Serie completa"
    if meta.season is None:
        return "Serie (sin temporada detectada)"
    if meta.season_end and meta.season_end != meta.season:
        return f"Pack de varias temporadas (T{meta.season}–T{meta.season_end})"
    if meta.episodes:
        return f"Varios episodios de la temporada {meta.season} (E{meta.episodes[0]}–E{meta.episodes[-1]})"
    if meta.episode is None:
        return f"Pack de la temporada {meta.season}"
    return f"Episodio {meta.episode} de la temporada {meta.season}"


def _normalise_source(source: object, other: object) -> str | None:
    if not isinstance(source, str):
        return None
    is_rip = other == "Rip" or (isinstance(other, list) and "Rip" in other)
    if source == "Web":
        return "WEBRip" if is_rip else "WEB-DL"
    if source == "Blu-ray":
        return "BluRay"
    if source == "Ultra HD Blu-ray":
        return "UHD BluRay"
    return source


_DISC_SOURCES = {"BluRay", "UHD BluRay", "DVD", "HD-DVD"}
_ENCODER_TOKEN = re.compile(r"\b(x26[45]|xvid|divx|svt-?av1)\b", re.IGNORECASE)
_REMUX_CODEC_TOKEN = re.compile(r"\b(avc|hevc|vc-?1|mpeg-?2)\b", re.IGNORECASE)


def derive_release_type(source: str | None, filename: str, other: object = None) -> str | None:
    """The tracker type from what the name says; None when it cannot tell (MediaInfo may decide later).

    Web and broadcast sources map to themselves. A disc source can be a Full Disc, a Remux or an Encode:
    "Complete" or a disc folder means Full Disc, "Remux" means Remux, "Rip" or an x264/x265 token means
    Encode, and a bare AVC/HEVC/VC-1 token (what remuxes are labelled with) means Remux.
    """
    if source in ("WEB-DL", "WEBRip", "HDTV"):
        return source
    if source not in _DISC_SOURCES:
        return None
    flags = {o for o in (other if isinstance(other, list) else [other]) if o}
    if "Complete" in flags and not _ENCODER_TOKEN.search(filename) and "remux" not in filename.lower():
        return "Full Disc"
    if "Remux" in flags or "remux" in filename.lower():
        return "Remux"
    if "Rip" in flags or _ENCODER_TOKEN.search(filename):
        return "Encode"
    if _REMUX_CODEC_TOKEN.search(filename):
        return "Remux"
    return None


_ENCODER_LIBRARY = re.compile(r"x26[45]|svt|aom|xvid|libx", re.IGNORECASE)


def _normalise_video(codec: object) -> str | None:
    if not isinstance(codec, str):
        return None
    return {"H.264": "H.264", "H.265": "HEVC", "MPEG-4": "MPEG-4"}.get(codec, codec)


def is_standard_definition(resolution: str | None) -> bool:
    """True for 576 lines or fewer ("480p", "576i", "360p"...). Unknown or unparsable values are not SD."""
    match = re.fullmatch(r"(\d{3,4})[pi]", (resolution or "").strip().lower())
    return match is not None and int(match.group(1)) <= 576


def resolution_label(width: int | None, height: int | None) -> str | None:
    """Standard label from the frame size. Uses the wider of the real height and the 16:9 height
    implied by the width, so cinemascope crops (1920x800) still count as 1080p."""
    if not width and not height:
        return None
    effective = max(height or 0, round((width or 0) * 9 / 16))
    for label, floor in (("2160p", 1700), ("1080p", 900), ("720p", 650), ("576p", 530)):
        if effective >= floor:
            return label
    return "480p"


_VIDEO_FORMATS = {"AVC": "H.264", "HEVC": "HEVC", "AV1": "AV1", "VP9": "VP9", "MPEG Video": "MPEG-2"}
_AUDIO_FORMATS = {
    "AAC": "AAC", "AC-3": "DD", "E-AC-3": "DDP", "DTS": "DTS", "MLP FBA": "TrueHD",
    "FLAC": "FLAC", "Opus": "OPUS", "MPEG Audio": "MP3", "Vorbis": "Vorbis",
}
_CHANNELS = {1: "1.0", 2: "2.0", 3: "2.1", 6: "5.1", 8: "7.1"}


def _type_from_streams(streams: dict) -> str:
    """Encode or Remux for a disc source the name did not settle: an x264/x265-style writing library means an
    encode; without one, a video bitrate near the disc's own means a remux. A heuristic, editable in review."""
    if _ENCODER_LIBRARY.search(str(streams.get("writing_library") or "")):
        return "Encode"
    try:
        bitrate = int(streams.get("bit_rate") or 0)
        uhd = int(streams.get("height") or 0) >= 1600
    except (TypeError, ValueError):
        return "Encode"
    return "Remux" if bitrate >= (40_000_000 if uhd else 14_000_000) else "Encode"


_WEBRIP_SIGNATURE = re.compile(r"x265|lavc|ffmpeg|hevc_|h264_|svt|aom|handbrake", re.IGNORECASE)


def apply_mediainfo(meta: MediaMetadata, streams: dict) -> MediaMetadata:
    """Fill what the file name did not say (resolution, codecs, channels) from MediaInfo, and the data the NOBS-style name uses
    (audio tracks and their languages, subtitles, HDR, bit depth)."""
    update: dict[str, object] = {}
    if streams.get("audio_tracks"):
        update["audio_tracks"] = [AudioTrack(**t) for t in streams["audio_tracks"]]
    if streams.get("subtitle_languages"):
        update["subtitle_languages"] = list(streams["subtitle_languages"])
    if streams.get("hdr"):
        update["hdr"] = streams["hdr"]
    if streams.get("bit_depth"):
        try:
            update["bit_depth"] = int(streams["bit_depth"])
        except (TypeError, ValueError):
            pass
    # A WEB-DL whose video carries an encoder's signature was recoded: it is a WEBRip, whatever the name says.
    if meta.release_type == "WEB-DL" and _WEBRIP_SIGNATURE.search(str(streams.get("writing_library") or "")):
        update["release_type"] = "WEBRip"
        update["source"] = "WEBRip"
    if not meta.resolution:
        update["resolution"] = resolution_label(streams.get("width"), streams.get("height"))
    if not meta.release_type and meta.source in _DISC_SOURCES:
        update["release_type"] = _type_from_streams(streams)
    if not meta.video_codec and streams.get("video_codec") in _VIDEO_FORMATS:
        update["video_codec"] = _VIDEO_FORMATS[streams["video_codec"]]
    if not meta.audio_codec and streams.get("audio_codec") in _AUDIO_FORMATS:
        update["audio_codec"] = _AUDIO_FORMATS[streams["audio_codec"]]
    if not meta.audio_channels:
        try:
            update["audio_channels"] = _CHANNELS.get(int(streams.get("audio_channels") or 0))
        except (TypeError, ValueError):
            pass
    return meta.model_copy(update={k: v for k, v in update.items() if v})


def build_game_name(meta: MediaMetadata) -> str:
    """Dotted game name: ``Super.Mario.World.1990.SNES`` (title, release year, platform key or name)."""
    parts = [meta.title, str(meta.year) if meta.year else "", meta.platform or ""]
    name = _ILLEGAL.sub("", " ".join(p for p in parts if p))
    return _SPACES.sub(".", name).strip(".")


def build_release_name(meta: MediaMetadata) -> str:
    """Scene-style dotted name, e.g. ``Movie.Title.2020.1080p.WEB-DL.H.264-GROUP``."""
    if meta.kind is MediaKind.GAME:
        return build_game_name(meta)
    if meta.is_pack:                       # a pack of movies: its own title, no year or codecs (they differ from one movie to the next)
        name = _SPACES.sub(".", _ILLEGAL.sub("", " ".join(t for t in (meta.title, meta.resolution, meta.source) if t))).strip(".")
        return f"{name}-{_ILLEGAL.sub('', meta.release_group)}" if meta.release_group else name
    parts: list[str] = [meta.title]
    tag = tv_tag(meta) if meta.kind is MediaKind.TV else None
    if tag:
        parts.append(tag)
    elif meta.year:
        parts.append(str(meta.year))
    audio = f"{meta.audio_codec}{meta.audio_channels}" if meta.audio_codec and meta.audio_channels else meta.audio_codec
    tokens = [meta.resolution]
    if meta.release_type == "Full Disc":
        tokens.append("COMPLETE")
    tokens.append(meta.source)
    if meta.release_type == "Remux":
        tokens.append("REMUX")
    tokens += [audio, meta.video_codec]
    parts.extend(t for t in tokens if t)
    name = ".".join(parts)
    name = _ILLEGAL.sub("", name)
    name = _SPACES.sub(".", name).strip(".")
    if meta.release_group:
        name = f"{name}-{_ILLEGAL.sub('', meta.release_group)}"
    return name

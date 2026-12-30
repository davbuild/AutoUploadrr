"""Release names written from a template, for trackers that ask for their own order (NOBS: ``Tulsa King 2022 S04E09 1080p SKY WEB-DL DUAL DD+ 5.1 H.264-SPWEB``).

The template is plain text with ``{placeholders}``; each one is already formatted (``{aka}`` is ``AKA Original Title``, ``{ds4k}`` is
``DS4K``...) and empty when it does not apply, so the template only decides the order. Empty values leave no double spaces, no ``[]``
or ``()`` and no dash before a missing group.
"""

from __future__ import annotations

import re

from app.uploader.models import AudioTrack, MediaKind, MediaMetadata
from app.uploader.naming import is_standard_definition

# Order for Encode, WEB-DL, WEBRip and HDTV.
NOBS_WEB_TEMPLATE = ("{title} {aka} {year} {tvtag} {montage} {ratio} {hybrid} {repack} {resolution} {ds4k} {edition} {three_d} "
                     "{source} {type} {audio} {hi10p} {hdr} {codec}-{group}")
# Order for a full disc and a Remux.
NOBS_DISC_TEMPLATE = ("{title} {aka} {year} {tvtag} {montage} {ratio} {hybrid} {repack} {resolution} {edition} {region} {three_d} "
                      "{source} {type} {hi10p} {hdr} {codec} {audio}-{group}")
NOBS_GAME_TEMPLATE = "{title} ({year}) [{platform}]"

# What the button in Settings > General fills in; every template stays editable.
NAME_TEMPLATE_DEFAULTS: dict[str, str] = {
    "name_template": NOBS_WEB_TEMPLATE, "name_template_disc": NOBS_DISC_TEMPLATE, "name_template_game": NOBS_GAME_TEMPLATE,
}

NAME_PLACEHOLDERS: dict[str, str] = {
    "title": "título (el de España si lo hay)", "aka": "«AKA título original» si es distinto", "year": "año", "tvtag": "S01E05, S01E05E06, S01E05-08, S05",
    "montage": "montaje (Director's Cut, Extended...)", "ratio": "IMAX, Open Matte...", "hybrid": "Hybrid", "repack": "REPACK, PROPER, RERip",
    "resolution": "resolución (vacía en DVD)", "ds4k": "DS4K", "edition": "edición (Remastered, Criterion Collection...)",
    "region": "región del disco", "three_d": "3D", "source": "servicio (WEB) o soporte (BluRay, UHD BluRay...)", "type": "REMUX, WEB-DL o WEBRip",
    "audio": "idioma, códec, canales y objeto de todas las pistas (DUAL DD+ 5.1)", "hi10p": "Hi10P", "hdr": "HDR, DV, HDR10+...",
    "dual": "Dual-Audio (dos idiomas) o Multi-Audio (tres o más)", "audio_spec": "códec, canales y objeto, sin idioma (DD+ 5.1 Atmos)",
    "languages": "idiomas del audio con su nombre (Latino-Castellano)", "movie_year": "año, solo en películas",
    "codec": "códec de vídeo según el tipo (H.264, x265, HEVC...)", "group": "grupo (sin guion)", "platform": "plataforma (juegos)",
}

# MediaInfo language -> the three letters the tracker writes. Anything else: the first three letters of its name in Spanish.
DEFAULT_LANGUAGE_CODES: dict[str, str] = {
    "es": "ESP", "es-es": "ESP", "es-419": "LAT", "es-mx": "LAT", "es-ar": "LAT", "es-co": "LAT", "es-cl": "LAT", "es-us": "LAT", "es-la": "LAT",
    "ca": "CAT", "eu": "EUS", "gl": "GAL", "en": "ING", "fr": "FRA", "de": "ALE", "it": "ITA", "pt": "POR", "pt-br": "POR", "pt-pt": "POR",
    "ja": "JAP", "ko": "COR", "zh": "CHI", "cmn": "CHI", "yue": "CHI", "ru": "RUS", "nl": "HOL", "sv": "SUE", "da": "DAN", "no": "NOR", "nb": "NOR",
    "fi": "FIN", "pl": "POL", "tr": "TUR", "ar": "ARA", "he": "HEB", "hi": "HIN", "th": "TAI", "el": "GRI", "cs": "CHE", "hu": "HUN", "ro": "RUM",
    "uk": "UCR", "vi": "VIE", "id": "IND",
}

_CASTILIAN = {"ESP"}
# What {languages} writes for each code; a code without a name here is written as it is.
_LANGUAGE_NAMES = {"LAT": "Latino", "ESP": "Castellano", "CAT": "Catalán", "EUS": "Euskera", "GAL": "Gallego", "ING": "Inglés", "FRA": "Francés",
                   "ALE": "Alemán", "ITA": "Italiano", "POR": "Portugués", "JAP": "Japonés", "COR": "Coreano", "CHI": "Chino", "RUS": "Ruso"}
# A Spanish track often says it is the Latin American one only in its title ("Latino", "Español (Latinoamérica)").
_LATIN_TITLE = re.compile(r"latin|latam|\blat\b|m[eé]xic|hispanoam", re.IGNORECASE)
_PLACEHOLDER = re.compile(r"\{(\w+)\}")


def unknown_name_placeholders(template: str) -> list[str]:
    return list(dict.fromkeys(n for n in _PLACEHOLDER.findall(template) if n not in NAME_PLACEHOLDERS))


def language_code(iso: str, overrides: dict[str, str] | None = None) -> str:
    """Three letters for a MediaInfo language ("es-419" -> LAT); "" when the track has no language marked."""
    key = iso.strip().lower().replace("_", "-")
    if not key:
        return ""
    table = {**DEFAULT_LANGUAGE_CODES, **{k.strip().lower(): v.strip().upper() for k, v in (overrides or {}).items() if v.strip()}}
    return table.get(key) or table.get(key.split("-")[0]) or key.split("-")[0][:3].upper()


def _is_extra_track(track: AudioTrack) -> bool:
    title = track.title.lower()
    return any(word in title for word in ("comment", "descripci", "audio description", "commentary"))


def _spec(track: AudioTrack) -> str:
    return " ".join(p for p in (track.codec, track.channels, track.obj) if p)


def _main_tracks(meta: MediaMetadata, overrides: dict[str, str] | None = None) -> dict[str, AudioTrack]:
    """One track per marked language (the first, or the one marked default), without commentaries, in the order they come."""
    main: dict[str, AudioTrack] = {}
    for track in (t for t in meta.audio_tracks if not _is_extra_track(t)):
        code = language_code(track.language, overrides)
        if code == "ESP" and _LATIN_TITLE.search(track.title):
            code = language_code("es-419", overrides)
        if code and (code not in main or (track.default and not main[code].default)):
            main[code] = track
    return main


def audio_spec(meta: MediaMetadata, overrides: dict[str, str] | None = None) -> str:
    """``DD+ 5.1 Atmos``: the Castilian track's, else the first one's; without tracks, what the file name said."""
    main = _main_tracks(meta, overrides)
    tracks = [main[c] for c in main if c in _CASTILIAN] + list(main.values()) + [t for t in meta.audio_tracks if not _is_extra_track(t)]
    return _spec(tracks[0]) if tracks else " ".join(p for p in (meta.audio_codec, meta.audio_channels) if p)


def language_names(meta: MediaMetadata, overrides: dict[str, str] | None = None) -> list[str]:
    """``["Latino", "Castellano", ...]``: the two Spanish ones first, the rest as they come."""
    codes = sorted(_main_tracks(meta, overrides), key=lambda c: {"LAT": 0, "ESP": 1}.get(c, 2))
    return [_LANGUAGE_NAMES.get(c, c) for c in codes]


def audio_block(meta: MediaMetadata, overrides: dict[str, str] | None = None) -> str:
    """``DUAL DD+ 5.1`` / ``ESP DD 5.1 ING DTS-HD MA 7.1`` / ``VOSE ING DD 5.1`` / ``VO ING DTS 5.1`` / ``LAT DD+ 5.1``."""
    tracks = [t for t in meta.audio_tracks if not _is_extra_track(t)]
    main = _main_tracks(meta, overrides)
    if not main:
        if not tracks:
            return " ".join(p for p in (meta.audio_codec, meta.audio_channels) if p)
        return " ".join(p for p in (tracks[0].codec, tracks[0].channels, tracks[0].obj) if p)
    latin = {"LAT", language_code("es-419", overrides)}   # es-mx and the rest stay LAT when only es-419 is renamed
    ordered = sorted(main.items(), key=lambda kv: kv[0] not in _CASTILIAN)      # castellano first, the rest as they came

    # DUAL is Castilian plus another language with the same audio; Castilian plus Latino is two Spanish tracks, written out.
    if len(ordered) == 2 and ordered[0][0] in _CASTILIAN and ordered[1][0] not in latin and len({_spec(t) for _, t in ordered}) == 1:
        return f"DUAL {_spec(ordered[0][1])}".strip()
    parts: list[str] = []
    if not any(code in _CASTILIAN or code in latin for code, _ in ordered):
        spanish_subs = any(s.lower().split("-")[0] == "es" and s.lower() not in ("es-419", "es-mx") for s in meta.subtitle_languages)
        parts.append("VOSE" if spanish_subs else "VO")
    for code, track in ordered:
        parts.append(f"{code} {_spec(track)}".strip())
    return " ".join(parts)


_FAMILY = (("av1", "AV1"), ("vp9", "VP9"), ("vc-1", "VC-1"), ("vc1", "VC-1"), ("mpeg-2", "MPEG-2"), ("mpeg video", "MPEG-2"), ("mpeg2", "MPEG-2"),
           ("xvid", "XviD"), ("hevc", "HEVC"), ("h.265", "HEVC"), ("h265", "HEVC"), ("x265", "HEVC"), ("avc", "AVC"), ("h.264", "AVC"),
           ("h264", "AVC"), ("x264", "AVC"))


def video_family(codec: str | None) -> str:
    low = (codec or "").lower()
    return next((family for needle, family in _FAMILY if needle in low), "")


def video_codec_label(meta: MediaMetadata) -> str:
    """The codec the way this type of release writes it: H.264/H.265 for a WEB-DL, x264/x265 for an Encode or WEBRip, AVC/HEVC for a Remux or disc."""
    family = video_family(meta.video_codec)
    release_type = meta.release_type or ""
    if release_type in ("Full Disc", "Remux"):
        return "" if _is_dvd(meta) else family
    if release_type == "WEB-DL":
        return {"AVC": "H.264", "HEVC": "H.265"}.get(family, family)
    if release_type in ("Encode", "WEBRip"):
        return {"AVC": "x264", "HEVC": "x265", "MPEG-2": "XviD"}.get(family, family)
    return {"AVC": "H.264", "HEVC": "H.265"}.get(family, family)             # HDTV


def _is_dvd(meta: MediaMetadata) -> bool:
    return "dvd" in (meta.source or "").lower()


def _source_label(meta: MediaMetadata) -> str:
    release_type, source = meta.release_type or "", meta.source or ""
    if release_type in ("WEB-DL", "WEBRip"):
        return meta.service or ""
    if release_type == "HDTV":
        return "HDTV"
    if release_type == "Full Disc":
        return {"BluRay": "Blu-ray", "UHD BluRay": "UHD Blu-ray"}.get(source, source)
    if release_type == "Encode" and _is_dvd(meta):
        return "DVDRip"
    return source


def _tv_tag(meta: MediaMetadata) -> str:
    if meta.kind is not MediaKind.TV or meta.season is None:
        return ""
    tag = f"S{meta.season:02d}"
    if meta.season_end and meta.season_end != meta.season:
        return f"{tag}-S{meta.season_end:02d}"
    episodes = meta.episodes or ([meta.episode] if meta.episode is not None else [])
    if not episodes:
        return tag
    if len(episodes) >= 3 and episodes == list(range(episodes[0], episodes[-1] + 1)):
        return f"{tag}E{episodes[0]:02d}-{episodes[-1]:02d}"
    return tag + "".join(f"E{e:02d}" for e in episodes)


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def name_values(meta: MediaMetadata, language_codes: dict[str, str] | None = None) -> dict[str, str]:
    title = (meta.title_es or meta.title or "").strip()
    original = (meta.original_title or "").strip()
    aka = f"AKA {original}" if original and _norm(original) != _norm(title) else ""
    release_type = meta.release_type or ""
    sd_dvd = _is_dvd(meta)
    languages = language_names(meta, language_codes)
    return {
        "title": title, "aka": aka, "year": str(meta.year or ""), "tvtag": _tv_tag(meta), "montage": meta.montage or "", "ratio": meta.ratio or "",
        "hybrid": "Hybrid" if meta.hybrid else "", "repack": meta.repack or "", "resolution": "" if sd_dvd else (meta.resolution or ""),
        "ds4k": "DS4K" if meta.ds4k else "", "edition": meta.edition or "", "region": (meta.region or "") if release_type == "Full Disc" else "",
        "three_d": "3D" if meta.three_d else "", "source": _source_label(meta),
        "type": {"Remux": "REMUX", "WEB-DL": "WEB-DL", "WEBRip": "WEBRip"}.get(release_type, ""),
        "audio": audio_block(meta, language_codes), "hi10p": "Hi10P" if (meta.bit_depth == 10 and not meta.hdr and video_family(meta.video_codec) == "AVC") else "",
        "hdr": meta.hdr or "", "codec": video_codec_label(meta), "group": (meta.release_group or "").strip(" -"),
        "platform": meta.platform_key or meta.platform or "",
        "dual": "Multi-Audio" if len(languages) > 2 else "Dual-Audio" if len(languages) == 2 else "",
        "audio_spec": audio_spec(meta, language_codes), "languages": "-".join(languages),
        "movie_year": str(meta.year or "") if meta.kind is MediaKind.MOVIE else "",
    }


_EMPTY_BRACKETS = re.compile(r"\s*(\[\s*\]|\(\s*\))")
_SPACES = re.compile(r"\s{2,}")


def render_name(template: str, meta: MediaMetadata, language_codes: dict[str, str] | None = None) -> str:
    """Fill the template; unknown {names} stay as typed. Empty values leave no gaps."""
    values = name_values(meta, language_codes)
    text = _PLACEHOLDER.sub(lambda m: values.get(m.group(1), m.group(0)), template)
    text = _EMPTY_BRACKETS.sub("", text)
    text = _SPACES.sub(" ", text.replace("\n", " ")).strip()
    return re.sub(r"\s*-\s*$", "", text).strip()


def template_for(meta: MediaMetadata, web: str, disc: str, game: str) -> str:
    """The template that applies to this release; "" when the tracker has none for it (it then gets the plain name)."""
    if meta.kind is MediaKind.GAME:
        return game
    return disc if (meta.release_type or "") in ("Full Disc", "Remux") else web


def audio_without_language(meta: MediaMetadata) -> list[int]:
    """1-based numbers of the audio tracks that carry no language."""
    return [i for i, t in enumerate(meta.audio_tracks, 1) if not t.language.strip() and not _is_extra_track(t)]


__all__ = ["NAME_PLACEHOLDERS", "NAME_TEMPLATE_DEFAULTS", "NOBS_DISC_TEMPLATE", "NOBS_GAME_TEMPLATE", "NOBS_WEB_TEMPLATE", "audio_without_language", "is_standard_definition",
           "language_code", "render_name", "template_for", "unknown_name_placeholders"]

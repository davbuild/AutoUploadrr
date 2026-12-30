from __future__ import annotations

from enum import Enum
from pathlib import Path

from pydantic import BaseModel, Field


class MediaKind(str, Enum):
    MOVIE = "movie"
    TV = "tv"
    GAME = "game"


class PackItem(BaseModel):
    """One movie or game of a pack: where it is (relative to the release path) and what it was identified as."""

    path: str
    title: str = ""
    year: int | None = None
    tmdb_id: int | None = None      # movies: the title Radarr was told about
    platform: str | None = None     # games: the platform key it is filed under in RomM


class AudioTrack(BaseModel):
    """One audio track as MediaInfo reports it: the tracker-facing codec label ("DD+", "DTS-HD MA"), channels ("5.1"), object audio and language."""

    language: str = ""          # ISO code as MediaInfo gives it ("es", "es-419", "en"); empty when the track has none marked
    codec: str = ""             # NOBS label: DD, DD+, TrueHD, DTS, DTS-HD MA, AAC...
    channels: str = ""          # "5.1", "2.0"
    obj: str = ""               # "Atmos", "DTS:X" or ""
    title: str = ""
    default: bool = False


class MediaMetadata(BaseModel):
    """Everything the uploader knows about a release before talking to a tracker."""

    kind: MediaKind
    title: str
    year: int | None = None
    season: int | None = None   # first season; a pack of one season has season set and no episode
    season_end: int | None = None  # last season of a multi-season pack (S01-S03)
    episode: int | None = None  # first episode; None for packs (UNIT3D reads episode 0 as "whole season")
    episodes: list[int] = Field(default_factory=list)  # every episode when a file holds several (S01E01E02)
    complete_series: bool = False  # "Complete Series" with no season number
    tmdb_id: int | None = None
    imdb_id: int | None = None
    tvdb_id: int | None = None
    resolution: str | None = None  # "1080p", "2160p", ...
    source: str | None = None  # where the picture comes from: "WEB-DL", "BluRay", "UHD BluRay", "HDTV", "DVD"...
    # What the tracker files it under: "Full Disc", "Remux", "Encode", "WEB-DL", "WEBRip" or "HDTV".
    # A BluRay source can be any of the first three, so it is kept apart from `source`.
    release_type: str | None = None
    video_codec: str | None = None  # "H.264", "HEVC", ...
    audio_codec: str | None = None
    audio_channels: str | None = None
    release_group: str | None = None
    # What the NOBS-style name needs and the plain name never did.
    title_es: str | None = None          # the title it is distributed under in Spain (TMDb translation), when it differs from `title`
    original_title: str | None = None
    service: str | None = None           # streaming service of a WEB-DL / WEBRip: "NF", "AMZN", "SKY"...
    audio_tracks: list[AudioTrack] = Field(default_factory=list)
    subtitle_languages: list[str] = Field(default_factory=list)
    hdr: str | None = None               # "HDR", "HDR10+", "DV", "DV HDR", "DV HDR10+", "HLG", "PQ10"; None for SDR
    bit_depth: int | None = None
    montage: str | None = None           # "Director's Cut", "Extended"...
    ratio: str | None = None             # "IMAX", "Open Matte", "MAR"
    edition: str | None = None           # "Remastered", "Criterion Collection"...
    region: str | None = None            # full discs: three letters
    hybrid: bool = False
    repack: str | None = None            # "REPACK", "REPACK2", "PROPER", "RERip"
    ds4k: bool = False
    three_d: bool = False
    overview: str | None = None
    poster_url: str | None = None
    trailer_url: str | None = None
    # Games (identified through IGDB instead of TMDb)
    igdb_id: int | None = None
    igdb_slug: str | None = None
    platform_key: str | None = None   # short key ("PS4", "SNES"): what the tracker category and type are chosen by
    platform: str | None = None    # display name ("PlayStation 4") once known; the short key before IGDB answers
    variants: list[str] = Field(default_factory=list)    # games: "beta", "proto"... read from the name (games.VARIANTS)
    genres: list[str] = Field(default_factory=list)
    companies: list[str] = Field(default_factory=list)
    game_files: list[str] = Field(default_factory=list)   # "name  size" lines for the GameInfo block of the description
    # A pack of several movies or games in one torrent: it has a title of its own (no TMDb / IGDB entry) and these items.
    is_pack: bool = False
    pack_items: list[PackItem] = Field(default_factory=list)


class Release(BaseModel):
    """A file or folder on disk plus the data derived from it."""

    path: Path
    meta: MediaMetadata
    name: str  # final release name, set by naming.build_release_name
    mediainfo_text: str = ""
    description: str | None = None  # user-edited base description; None means "generate it"
    description_overrides: dict[str, str] = Field(default_factory=dict)  # tracker name -> its own base text
    name_overrides: dict[str, str] = Field(default_factory=dict)  # tracker name -> the exact name to send there (written by hand in the review)
    screenshot_width: int = 350  # width used in [img=N] for the screenshots block
    screenshot_urls: list[str] = Field(default_factory=list)
    torrent_path: Path | None = None
    info_hash: str | None = None
    warnings: list[str] = Field(default_factory=list)  # things to look at in the review that no tracker rule covers (gaps in a pack)


class TrackerResult(BaseModel):
    tracker: str
    ok: bool
    url: str | None = None
    torrent_id: str | None = None
    error: str | None = None

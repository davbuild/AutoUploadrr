from __future__ import annotations

from pathlib import Path

from pymediainfo import MediaInfo

from app.uploader.naming import episodes_in

VIDEO_EXTENSIONS = {".mkv", ".mp4", ".m4v", ".avi", ".ts", ".m2ts", ".mov", ".webm", ".vob"}


def detect_disc(path: Path) -> str | None:
    """"BluRay" or "DVD" when ``path`` is a disc folder (BDMV or VIDEO_TS at its top level), else None."""
    if not path.is_dir():
        return None
    names = {child.name.upper() for child in path.iterdir() if child.is_dir()}
    if "BDMV" in names:
        return "BluRay"
    if "VIDEO_TS" in names:
        return "DVD"
    return None


_EXTRA_FOLDERS = {"sample", "samples", "extras", "featurettes", "behind the scenes", "trailers"}


def _is_extra(video: Path, root: Path) -> bool:
    """Samples and bonus material are not the release itself."""
    relative = video.relative_to(root)
    return any(part.lower() in _EXTRA_FOLDERS for part in relative.parts[:-1]) or video.stem.lower().endswith("sample")


def list_videos(path: Path) -> list[Path]:
    """Every video of a release (the file itself, or the ones under a folder), samples and extras left out."""
    if path.is_file():
        return [path]
    videos = sorted(p for p in path.rglob("*") if p.is_file() and p.suffix.lower() in VIDEO_EXTENSIONS)
    return [v for v in videos if not _is_extra(v, path)] or videos


def representative_video(path: Path) -> Path:
    """The file MediaInfo and the screenshots are taken from.

    A season pack is described by its first episode (that is what trackers expect), anything else by its
    biggest video, which for a movie is the movie.
    """
    videos = list_videos(path)
    if not videos:
        raise FileNotFoundError(f"No video files found under {path}")
    if len(videos) > 1:
        numbered = [(pair[0], video) for video in videos if (pair := episodes_in([video.name]))]
        if len(numbered) >= 2:
            return min(numbered, key=lambda item: item[0])[1]
    return max(videos, key=lambda p: p.stat().st_size)


def content_size(path: Path) -> int:
    """Total bytes of a file, or of every file under a folder; 0 when it cannot be read."""
    try:
        if path.is_file():
            return path.stat().st_size
        return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())
    except OSError:
        return 0


def mediainfo_text(video: Path) -> str:
    """Full MediaInfo report as plain text, for the tracker's mediainfo field."""
    return MediaInfo.parse(str(video), output="text", full=False)


def duration_seconds(video: Path) -> float:
    info = MediaInfo.parse(str(video))
    for track in info.tracks:
        if track.track_type == "General" and track.duration:
            return float(track.duration) / 1000.0
    raise ValueError(f"Could not read duration of {video}")


_CHANNEL_LABELS = {1: "1.0", 2: "2.0", 3: "2.1", 4: "4.0", 5: "5.0", 6: "5.1", 7: "6.1", 8: "7.1"}


def audio_codec_label(track) -> str:
    """The codec as NOBS writes it (DD, DD+, TrueHD, DTS-HD MA...) from a MediaInfo audio track."""
    fmt = str(getattr(track, "format", "") or "")
    commercial = str(getattr(track, "commercial_name", "") or "").lower()
    profile = str(getattr(track, "format_profile", "") or "")
    extra = str(getattr(track, "format_additionalfeatures", "") or "")
    if fmt == "AC-3":
        return "DD EX" if "ex" in profile.lower().split() or "surround ex" in commercial else "DD"
    if fmt == "E-AC-3":
        return "DD+ EX" if "ex" in profile.lower().split() else "DD+"
    if fmt == "MLP FBA":
        return "TrueHD"
    if fmt == "DTS":
        if "xll x" in extra.lower() or "dts:x" in commercial:
            return "DTS:X"
        if "master audio" in commercial or "XLL" in extra:
            return "DTS-HD MA"
        if "high resolution" in commercial or "XBR" in extra:
            return "DTS-HD HRA"
        if "ES" in extra.split() or "dts-es" in commercial:
            return "DTS-ES"
        return "DTS"
    if fmt == "PCM":
        return "LPCM"
    if fmt == "MPEG Audio":
        return "MP2" if "layer 2" in profile.lower() else "MP3"
    return {"AAC": "AAC", "FLAC": "FLAC", "ALAC": "ALAC", "Opus": "Opus", "Vorbis": "Vorbis"}.get(fmt, fmt)


def audio_object(track) -> str:
    """"Atmos" or "Auro3D" (DTS:X is already the codec label), else ""."""
    text = " ".join(str(getattr(track, a, "") or "") for a in ("commercial_name", "format_additionalfeatures", "format_profile", "title")).lower()
    if "atmos" in text or "joc" in text.split() or "16-ch" in text:
        return "Atmos"
    return "Auro3D" if "auro" in text else ""


def hdr_label(track) -> str | None:
    """HDR, HDR10+, DV, DV HDR, DV HDR10+, HLG or PQ10 from a MediaInfo video track; None for SDR."""
    fmt = " ".join(str(getattr(track, a, "") or "") for a in ("hdr_format", "hdr_format_compatibility")).lower()
    transfer = str(getattr(track, "transfer_characteristics", "") or "").upper()
    dv = "dolby vision" in fmt
    plus = "hdr10+" in fmt or "st 2094 app 4" in fmt
    hdr10 = "hdr10" in fmt or "st 2086" in fmt
    if "HLG" in transfer or "ARIB STD-B67" in transfer:
        return "DV HLG" if dv else "HLG"
    if dv:
        return "DV HDR10+" if plus else ("DV HDR" if hdr10 else "DV")
    if plus:
        return "HDR10+"
    if hdr10:
        return "HDR"
    return "PQ10" if "PQ" in transfer or "SMPTE ST 2084" in transfer else None


def stream_summary(video: Path) -> dict:
    """Resolution, video/audio codec and channels as reported by MediaInfo, plus every audio track, the subtitle languages,
    the bit depth and the HDR format."""
    info = MediaInfo.parse(str(video))
    out: dict = {
        "width": None, "height": None, "video_codec": None, "audio_codec": None, "audio_channels": None,
        "writing_library": None, "bit_rate": None, "bit_depth": None, "hdr": None, "audio_tracks": [], "subtitle_languages": [],
    }
    for track in info.tracks:
        if track.track_type == "Video" and out["height"] is None:
            out["width"] = track.width
            out["height"] = track.height
            out["video_codec"] = track.format
            out["writing_library"] = track.writing_library or track.encoded_library_name   # "x264 core 164..."
            out["bit_rate"] = track.bit_rate or track.nominal_bit_rate
            out["bit_depth"] = track.bit_depth
            out["hdr"] = hdr_label(track)
        elif track.track_type == "Audio":
            if out["audio_codec"] is None:
                out["audio_codec"] = track.format
                out["audio_channels"] = track.channel_s
            try:
                count = int(track.channel_s or 0)
            except (TypeError, ValueError):
                count = 0
            out["audio_tracks"].append({
                "language": str(track.language or ""), "codec": audio_codec_label(track), "channels": _CHANNEL_LABELS.get(count, ""),
                "obj": audio_object(track), "title": str(track.title or ""), "default": str(track.default or "").lower() == "yes",
            })
        elif track.track_type == "Text" and track.language:
            out["subtitle_languages"].append(str(track.language))
    return out


def hdr_kind(video: Path) -> str | None:
    """'PQ' (HDR10 / Dolby Vision) or 'HLG' when the first video track is high dynamic range, else None."""
    info = MediaInfo.parse(str(video))
    for track in info.tracks:
        if track.track_type != "Video":
            continue
        transfer = (getattr(track, "transfer_characteristics", None) or "").upper()
        if "HLG" in transfer or "ARIB STD-B67" in transfer:
            return "HLG"
        if "PQ" in transfer or "SMPTE ST 2084" in transfer:
            return "PQ"
        if getattr(track, "hdr_format", None):          # Dolby Vision or HDR10+ without a transfer tag
            return "PQ"
        return None
    return None

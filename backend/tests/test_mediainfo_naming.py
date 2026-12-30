import pytest

from app.uploader.models import MediaKind, MediaMetadata
from app.uploader.naming import apply_mediainfo, build_release_name, resolution_label


@pytest.mark.parametrize(
    "width, height, expected",
    [
        (3840, 2160, "2160p"), (1920, 1080, "1080p"), (1920, 800, "1080p"),   # scope crop is still 1080p
        (1280, 720, "720p"), (1280, 544, "720p"), (720, 576, "576p"),
        (720, 480, "480p"), (320, 240, "480p"), (None, None, None),
    ],
)
def test_resolution_label(width, height, expected):
    assert resolution_label(width, height) == expected


def test_mediainfo_fills_only_what_is_missing():
    meta = MediaMetadata(kind=MediaKind.MOVIE, title="Big Buck Bunny", year=2008)
    streams = {"width": 1920, "height": 1080, "video_codec": "AVC", "audio_codec": "E-AC-3", "audio_channels": 6}
    out = apply_mediainfo(meta, streams)
    assert (out.resolution, out.video_codec, out.audio_codec, out.audio_channels) == ("1080p", "H.264", "DDP", "5.1")
    assert build_release_name(out) == "Big.Buck.Bunny.2008.1080p.DDP5.1.H.264"

    # values already parsed from the file name win over MediaInfo
    named = MediaMetadata(kind=MediaKind.MOVIE, title="X", resolution="2160p", video_codec="HEVC")
    kept = apply_mediainfo(named, streams)
    assert kept.resolution == "2160p" and kept.video_codec == "HEVC" and kept.audio_codec == "DDP"


def test_unknown_formats_and_channel_counts_are_ignored():
    meta = MediaMetadata(kind=MediaKind.MOVIE, title="X")
    out = apply_mediainfo(meta, {"width": 1920, "height": 1080, "video_codec": "Weird", "audio_codec": "?", "audio_channels": 5})
    assert out.video_codec is None and out.audio_codec is None and out.audio_channels is None
    assert out.resolution == "1080p"


def test_name_with_codec_but_no_channels():
    meta = MediaMetadata(kind=MediaKind.MOVIE, title="X", year=2000, audio_codec="AAC")
    assert build_release_name(meta) == "X.2000.AAC"

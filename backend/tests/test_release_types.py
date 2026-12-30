import shutil
import subprocess
from pathlib import Path

import pytest

from app.uploader.mediainfo import detect_disc, list_videos
from app.uploader.models import MediaKind, MediaMetadata, Release
from app.uploader.naming import apply_mediainfo, build_release_name, derive_release_type, parse_filename
from app.uploader.pipeline import UploadPipeline
from app.uploader.trackers.unit3d import (
    LEGACY_TYPE_IDS,
    STOCK_TYPE_IDS,
    Unit3dConfig,
    Unit3dTracker,
    payload_preview,
    resolve_ids,
    type_key,
)

# ---- what the name says -----------------------------------------------------------------------------

@pytest.mark.parametrize(
    "filename, source, release_type",
    [
        ("Movie.Name.2020.1080p.BluRay.x264-GRP.mkv", "BluRay", "Encode"),
        ("Movie.Name.2020.1080p.BluRay.DTS-HD.MA.5.1.x265-GRP.mkv", "BluRay", "Encode"),
        ("Movie.Name.2020.BDRip.x264-GRP.mkv", "BluRay", "Encode"),
        ("Movie.Name.2020.1080p.BluRay.AVC.REMUX-GRP.mkv", "BluRay", "Remux"),
        ("Movie.Name.2020.2160p.UHD.BluRay.REMUX.HDR.HEVC-GRP.mkv", "UHD BluRay", "Remux"),
        ("Movie.Name.2020.1080p.Blu-ray.AVC.DTS-HD.MA.5.1-GRP", "BluRay", "Remux"),   # AVC token, no encoder: a remux
        ("Movie.Name.2020.COMPLETE.BLURAY-GRP", "BluRay", "Full Disc"),
        ("Movie.Name.2020.NTSC.DVD9.COMPLETE-GRP", "DVD", "Full Disc"),
        ("Movie.Name.2020.DVDRip.x264-GRP.mkv", "DVD", "Encode"),
        ("Movie.Name.2020.1080p.WEB-DL.DDP5.1.H.264-GRP.mkv", "WEB-DL", "WEB-DL"),
        ("Movie.Name.2020.720p.WEBRip.x264-GRP.mkv", "WEBRip", "WEBRip"),
        ("Movie.Name.2020.1080p.HDTV.x264-GRP.mkv", "HDTV", "HDTV"),
    ],
)
def test_the_type_is_read_from_the_name(filename, source, release_type):
    meta = parse_filename(filename)
    assert (meta.source, meta.release_type) == (source, release_type)


def test_an_unclear_disc_name_leaves_the_type_open_for_mediainfo():
    meta = parse_filename("Movie.Name.2020.1080p.BluRay.DTS-HD.MA-GRP.mkv")
    assert meta.source == "BluRay" and meta.release_type is None
    assert derive_release_type(None, "whatever.mkv") is None and derive_release_type("Mystery", "x.mkv") is None


def test_a_complete_disc_that_names_an_encoder_is_not_a_full_disc():
    assert derive_release_type("BluRay", "Movie.COMPLETE.x264.mkv", "Complete") == "Encode"


# ---- MediaInfo decides what the name did not -----------------------------------------------------------

def _bluray(**kw) -> MediaMetadata:
    return MediaMetadata(kind=MediaKind.MOVIE, title="M", source="BluRay", **kw)


@pytest.mark.parametrize(
    "streams, expected",
    [
        ({"height": 1080, "writing_library": "x264 core 164 r3095", "bit_rate": 30_000_000}, "Encode"),   # library wins over bitrate
        ({"height": 1080, "writing_library": "x265 3.5", "bit_rate": 9_000_000}, "Encode"),
        ({"height": 1080, "writing_library": None, "bit_rate": 26_000_000}, "Remux"),
        ({"height": 1080, "writing_library": None, "bit_rate": 8_000_000}, "Encode"),
        ({"height": 2160, "writing_library": None, "bit_rate": 60_000_000}, "Remux"),
        ({"height": 2160, "writing_library": None, "bit_rate": 25_000_000}, "Encode"),   # high for 1080p, normal for 4K encodes
        ({"height": 1080, "writing_library": None, "bit_rate": None}, "Encode"),
    ],
)
def test_mediainfo_settles_an_undecided_disc_source(streams, expected):
    assert apply_mediainfo(_bluray(), streams).release_type == expected


def test_mediainfo_never_overrides_what_the_name_said_nor_touches_web_sources():
    assert apply_mediainfo(_bluray(release_type="Remux"), {"height": 1080, "writing_library": "x264", "bit_rate": 1}).release_type == "Remux"
    web = MediaMetadata(kind=MediaKind.MOVIE, title="M", source="WEB-DL", release_type="WEB-DL")
    assert apply_mediainfo(web, {"height": 1080, "writing_library": "x264"}).release_type == "WEB-DL"
    no_source = MediaMetadata(kind=MediaKind.MOVIE, title="M")
    assert apply_mediainfo(no_source, {"height": 1080, "writing_library": "x264"}).release_type is None


# ---- names -----------------------------------------------------------------------------------------------

def test_remux_and_complete_disc_names_carry_their_tokens():
    remux = parse_filename("Movie.Name.2020.1080p.BluRay.AVC.REMUX-GRP.mkv")
    assert build_release_name(remux) == "Movie.Name.2020.1080p.BluRay.REMUX.H.264-GRP"
    disc = MediaMetadata(kind=MediaKind.MOVIE, title="Movie Name", year=2020, resolution="1080p", source="BluRay", release_type="Full Disc")
    assert build_release_name(disc) == "Movie.Name.2020.1080p.COMPLETE.BluRay"
    encode = parse_filename("Movie.Name.2020.1080p.BluRay.x264-GRP.mkv")
    assert build_release_name(encode) == "Movie.Name.2020.1080p.BluRay.H.264-GRP"      # no extra token
    assert build_release_name(parse_filename("Movie.Name.2020.2160p.UHD.BluRay.REMUX.HDR.HEVC-GRP.mkv")).startswith(
        "Movie.Name.2020.2160p.UHD.BluRay.REMUX")


# ---- the tracker's type table --------------------------------------------------------------------------------

def _cfg(**kw) -> Unit3dConfig:
    return Unit3dConfig(name="T", base_url="https://t.example", api_key="k", announce_url="https://t.example/a/p", **kw)


def test_the_stock_table_tells_the_three_disc_types_apart():
    assert _cfg().type_ids == STOCK_TYPE_IDS == {"Full Disc": 1, "Remux": 2, "Encode": 3, "WEB-DL": 4, "WEBRip": 5, "HDTV": 6}
    for release_type, wanted in (("Full Disc", 1), ("Remux", 2), ("Encode", 3), ("WEB-DL", 4), ("WEBRip", 5), ("HDTV", 6)):
        ids, missing = resolve_ids(_cfg(), MediaMetadata(kind=MediaKind.MOVIE, title="M", resolution="1080p", release_type=release_type))
        assert ids["type_id"] == wanted and not missing


def test_a_map_that_was_never_customised_is_upgraded_but_a_customised_one_is_kept():
    assert _cfg(type_ids=dict(LEGACY_TYPE_IDS)).type_ids == STOCK_TYPE_IDS          # the old stock map, stored as-is
    custom = {"BluRay": 10, "Encode": 11, "WEB-DL": 12}
    assert _cfg(type_ids=custom).type_ids == custom
    changed_id = dict(LEGACY_TYPE_IDS, Encode=33)
    assert _cfg(type_ids=changed_id).type_ids == changed_id                          # one edited id: not the stock map


def test_old_maps_still_resolve_through_the_source():
    old = _cfg(type_ids={"BluRay": 10, "Encode": 11, "WEB-DL": 12})
    meta = MediaMetadata(kind=MediaKind.MOVIE, title="M", resolution="1080p", source="BluRay", release_type="Remux")
    assert type_key(old, meta) == "BluRay"                      # the tracker has no "Remux" entry: fall back to the source
    assert resolve_ids(old, meta)[0]["type_id"] == 10
    both = MediaMetadata(kind=MediaKind.MOVIE, title="M", resolution="1080p", source="BluRay", release_type="Encode")
    assert resolve_ids(old, both)[0]["type_id"] == 11           # the release type wins when the tracker knows it


def test_the_form_and_the_review_use_the_release_type():
    meta = MediaMetadata(kind=MediaKind.MOVIE, title="M", tmdb_id=1, resolution="1080p", source="BluRay", release_type="Remux")
    release = Release(path=Path("/x"), meta=meta, name="M")
    assert Unit3dTracker(_cfg())._form(release, False)["type_id"] == "2"
    rows = {f["label"]: f for f in payload_preview(_cfg(), release, False)["fields"]}
    assert rows["Tipo"]["value"] == "Remux" and rows["Tipo"]["sent"] == "type_id = 2"
    undecided = Release(path=Path("/x"), meta=meta.model_copy(update={"release_type": None}), name="M")
    assert any("para tipo" in p for p in payload_preview(_cfg(), undecided, False)["problems"])


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg needed for the sample video")
async def test_preparing_a_bdmv_folder_makes_it_a_full_disc(tmp_path):
    disc = tmp_path / "Movie Name 2020"            # the folder name says nothing; the BDMV structure does
    stream = disc / "BDMV" / "STREAM"
    stream.mkdir(parents=True)
    subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i", "testsrc=duration=2:size=320x240:rate=10", "-pix_fmt", "yuv420p",
                    "-f", "mpegts", str(stream / "00001.m2ts")], check=True, capture_output=True)
    release = await UploadPipeline(work_dir=tmp_path / "work").prepare(disc)
    assert release.meta.release_type == "Full Disc" and release.meta.source == "BluRay"
    assert "COMPLETE" in release.name and "BluRay" in release.name


# ---- disc folders -----------------------------------------------------------------------------------------------

def test_disc_structures_are_recognised(tmp_path):
    bd = tmp_path / "Movie.2020.COMPLETE.BLURAY-GRP"
    (bd / "BDMV" / "STREAM").mkdir(parents=True)
    (bd / "BDMV" / "STREAM" / "00001.m2ts").write_bytes(b"x" * 100)
    dvd = tmp_path / "Movie.DVD"
    (dvd / "video_ts").mkdir(parents=True)                       # any case
    (dvd / "video_ts" / "VTS_01_1.VOB").write_bytes(b"x" * 50)
    plain = tmp_path / "Plain"
    plain.mkdir()
    (plain / "a.mkv").write_bytes(b"x")
    assert detect_disc(bd) == "BluRay" and detect_disc(dvd) == "DVD"
    assert detect_disc(plain) is None and detect_disc(plain / "a.mkv") is None
    assert [p.name for p in list_videos(bd)] == ["00001.m2ts"] and [p.name for p in list_videos(dvd)] == ["VTS_01_1.VOB"]

import shutil
import subprocess
from pathlib import Path

import pytest

from app.uploader.mediainfo import list_videos, representative_video
from app.uploader.models import MediaKind, MediaMetadata, Release
from app.uploader.naming import (
    build_release_name,
    describe_scope,
    episodes_in,
    infer_pack,
    parse_filename,
    tv_tag,
)
from app.uploader.pipeline import UploadPipeline
from app.uploader.trackers.unit3d import Unit3dConfig, Unit3dTracker, payload_preview

# ---- reading names ----------------------------------------------------------------------------------

@pytest.mark.parametrize(
    "name, tag, scope",
    [
        ("Show.Name.S01E05.1080p.WEB-DL.H.264-GRP.mkv", "S01E05", "Episodio 5 de la temporada 1"),
        ("Show.Name.S01.1080p.WEB-DL.H.264-GRP", "S01", "Pack de la temporada 1"),
        ("Show Name Season 2 1080p WEB-DL", "S02", "Pack de la temporada 2"),
        ("Show.Name.S01E01E02.1080p.WEB-DL.H.264-GRP.mkv", "S01E01E02", "Varios episodios de la temporada 1 (E1–E2)"),
        ("Show.Name.S01E01-E03.1080p.WEB-DL.H.264-GRP.mkv", "S01E01-E03", "Varios episodios de la temporada 1 (E1–E3)"),
        ("Show.Name.S01-S03.1080p.BluRay.x264-GRP", "S01-S03", "Pack de varias temporadas (T1–T3)"),
        ("Show.Name.Complete.Series.1080p.BluRay.x264-GRP", "Complete.Series", "Serie completa"),
    ],
)
def test_tv_names_are_read_as_episode_pack_range_or_series(name, tag, scope):
    meta = parse_filename(name)
    assert meta.kind is MediaKind.TV
    assert tv_tag(meta) == tag and describe_scope(meta) == scope
    assert build_release_name(meta).startswith(f"Show.Name.{tag}.")


def test_multi_season_names_no_longer_crash_the_model():
    # guessit answers season=[1, 2, 3]; that used to be a validation error while preparing the job
    meta = parse_filename("Show.Name.S01-S03.1080p.BluRay.x264-GRP")
    assert (meta.season, meta.season_end, meta.episode) == (1, 3, None)


def test_a_double_episode_file_is_not_mistaken_for_a_pack():
    meta = parse_filename("Show.Name.S01E01E02.1080p.WEB-DL.H.264-GRP.mkv")
    assert (meta.season, meta.episode, meta.episodes) == (1, 1, [1, 2])   # first episode goes to the tracker


def test_movies_and_plain_episodes_are_unchanged():
    movie = parse_filename("Movie.Name.2020.1080p.BluRay.x264-GRP.mkv")
    assert build_release_name(movie).startswith("Movie.Name.2020.1080p") and describe_scope(movie) == "Película"
    assert build_release_name(parse_filename("Show.Name.S01E05.720p.WEB-DL-GRP.mkv")).startswith("Show.Name.S01E05.720p")


def test_a_folder_named_after_the_show_with_episodes_inside_is_a_pack():
    meta = parse_filename("Show Name")
    assert meta.season is None
    files = ["Show.Name.S02E01.mkv", "Show.Name.S02E02.mkv", "Show.Name.S02E03.mkv"]
    pack = infer_pack(meta, files)
    assert (pack.kind, pack.season, pack.episode) == (MediaKind.TV, 2, None) and build_release_name(pack).startswith("Show.Name.S02")
    # not a pack: one file, several seasons mixed, or files that name no episode
    assert infer_pack(meta, files[:1]) is meta
    assert infer_pack(meta, ["a.mkv", "b.mkv"]) is meta
    # several seasons mixed: a multi-season pack, which is uploaded one season at a time
    multi = infer_pack(meta, ["Show.Name.S01E01.mkv", "Show.Name.S02E01.mkv", "Show.Name.S03E01.mkv"])
    assert (multi.kind, multi.season, multi.season_end) == (MediaKind.TV, 1, 3)
    # a name that already says what it is wins over the files
    already = parse_filename("Show.Name.S03.1080p")
    assert infer_pack(already, files) is already


def test_episodes_in_ignores_files_that_are_not_single_episodes():
    assert episodes_in(["Show.S01E02.mkv", "Movie.2020.1080p.mkv", "Show.S01E01E02.mkv", "Show.S02E10.mkv"]) == [(1, 2), (1, 1), (2, 10)]


# ---- which file describes a pack ---------------------------------------------------------------------

def _touch(path: Path, size: int) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    return path


def test_a_pack_is_described_by_its_first_episode_not_its_biggest_file(tmp_path):
    _touch(tmp_path / "Show.Name.S01E02.mkv", 5000)
    first = _touch(tmp_path / "Show.Name.S01E01.mkv", 100)
    _touch(tmp_path / "Show.Name.S01E03.mkv", 9000)
    assert representative_video(tmp_path) == first


def test_a_movie_folder_is_described_by_its_biggest_video_and_samples_are_ignored(tmp_path):
    movie = _touch(tmp_path / "Movie.2020.1080p.mkv", 8000)
    _touch(tmp_path / "Sample" / "movie-sample.mkv", 50_000)          # bigger, but only a sample
    _touch(tmp_path / "Extras" / "Making.of.mkv", 60_000)
    _touch(tmp_path / "Movie.2020.1080p.nfo", 10)
    assert representative_video(tmp_path) == movie
    assert list_videos(tmp_path) == [movie]


def test_single_files_empty_folders_and_only_sample_folders(tmp_path):
    single = _touch(tmp_path / "one.mkv", 10)
    assert representative_video(single) == single
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(FileNotFoundError):
        representative_video(empty)
    only_sample = _touch(tmp_path / "s" / "Sample" / "x-sample.mkv", 10)
    assert representative_video(tmp_path / "s") == only_sample        # better than nothing


def test_seasons_sort_before_episodes(tmp_path):
    _touch(tmp_path / "Show.S02E01.mkv", 10)
    first = _touch(tmp_path / "Show.S01E09.mkv", 10)
    assert representative_video(tmp_path) == first


# ---- what the tracker receives ------------------------------------------------------------------------

def _cfg():
    return Unit3dConfig(name="T", base_url="https://t.example", api_key="k", announce_url="https://t.example/a/p")


def _tv(**kw) -> Release:
    meta = MediaMetadata(kind=MediaKind.TV, title="Show Name", tmdb_id=1, resolution="1080p", source="WEB-DL", **kw)
    return Release(path=Path("/x"), meta=meta, name=build_release_name(meta))


def test_the_form_sends_episode_zero_for_a_pack_and_the_first_episode_for_a_double():
    pack = Unit3dTracker(_cfg())._form(_tv(season=1), False)
    assert (pack["season_number"], pack["episode_number"]) == ("1", "0")
    double = Unit3dTracker(_cfg())._form(_tv(season=1, episode=4, episodes=[4, 5]), False)
    assert (double["season_number"], double["episode_number"]) == ("1", "4")


def test_the_review_says_what_kind_of_release_it_is():
    rows = {f["label"]: f for f in payload_preview(_cfg(), _tv(season=3), False)["fields"]}
    assert rows["Contenido"]["value"] == "Pack de la temporada 3"
    assert rows["Temporada / episodio"]["value"] == "3 / 0" and "temporada completa" in rows["Temporada / episodio"]["sent"]
    movie = payload_preview(_cfg(), Release(path=Path("/x"), meta=MediaMetadata(kind=MediaKind.MOVIE, title="M", tmdb_id=1,
                            resolution="1080p", source="WEB-DL"), name="M"), False)
    assert "Contenido" not in {f["label"] for f in movie["fields"]}


# ---- end to end on real files -----------------------------------------------------------------------------

@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg needed for the sample videos")
async def test_preparing_a_folder_pack_uses_the_first_episode_and_names_it_as_a_pack(tmp_path):
    pack = tmp_path / "Show Name"      # deliberately no S01 in the folder name
    pack.mkdir()
    for number, seconds in ((1, 2), (2, 4), (3, 3)):
        subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i", f"testsrc=duration={seconds}:size=320x240:rate=10",
                        "-pix_fmt", "yuv420p", str(pack / f"Show.Name.S01E0{number}.720p.WEB-DL.H.264-GRP.mkv")],
                       check=True, capture_output=True)
    release = await UploadPipeline(work_dir=tmp_path / "work").prepare(pack)
    assert (release.meta.kind, release.meta.season, release.meta.episode) == (MediaKind.TV, 1, None)
    assert release.name.startswith("Show.Name.S01.")            # a pack, not S01E01
    assert "S01E01" in release.mediainfo_text                   # MediaInfo comes from the first episode
    assert "S01E02" not in release.mediainfo_text


async def test_the_rename_hook_sees_a_folder_pack_as_a_series_not_a_movie(tmp_path, monkeypatch):
    pack = tmp_path / "Show Name"
    pack.mkdir()
    for number in (1, 2):
        _touch(pack / f"Show.Name.S01E0{number}.720p.WEB-DL.H.264-GRP.mkv", 10)

    class _Tmdb:
        async def enrich(self, meta):
            return meta.model_copy(update={"tmdb_id": 7})

        async def aclose(self):
            pass

    seen = []

    async def hook(content, meta):
        seen.append(meta.kind)
        raise RuntimeError("stop here")        # only the kind the hook is given matters

    pipeline = UploadPipeline(work_dir=tmp_path / "work", tmdb=_Tmdb(), rename_hook=hook)
    with pytest.raises(RuntimeError):
        await pipeline.prepare(pack)
    assert seen == [MediaKind.TV]

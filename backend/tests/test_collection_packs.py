"""Packs of several movies or games in one folder: detection, one torrent or one job per title, each title in its own library place."""

from pathlib import Path

from torf import Torrent

from app.config import get_settings
from app.uploader import collection
from app.uploader.collection import detect, pack_description, shots_per_item, spread, stage
from app.uploader.models import MediaKind, MediaMetadata, PackItem, Release, TrackerResult
from app.uploader.naming import build_release_name
from app.uploader.pipeline import UploadPipeline
from app.uploader.trackers.base import Tracker

CONFIG = "config = {'TRACKERS': {'T': {'announce_url': 'https://t.example/a/pk', 'api_key': 'k'}}}"


def _movies(folder: Path, names=("Alien.1979.1080p.BluRay.x264-GRP.mkv", "Aliens.1986.1080p.BluRay.x264-GRP.mkv")) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    for name in names:
        (folder / name).write_bytes(b"x" * 100)
    return folder


def test_a_folder_of_different_movies_is_a_pack_of_movies(tmp_path):
    found = detect(_movies(tmp_path / "Alien Saga"))
    assert found and found.kind is MediaKind.MOVIE and [p.name[:6] for p in found.items] == ["Alien.", "Aliens"]


def test_movies_in_their_own_folders_count_too(tmp_path):
    folder = tmp_path / "Saga"
    for title in ("Alien (1979)", "Aliens (1986)"):
        (folder / title).mkdir(parents=True)
        (folder / title / f"{title}.mkv").write_bytes(b"x" * 100)
    found = detect(folder)
    assert found and len(found.items) == 2


def test_one_movie_with_its_extras_is_not_a_pack(tmp_path):
    folder = _movies(tmp_path / "Alien", names=("Alien.1979.1080p.mkv", "Alien.1979.sample.mkv"))
    (folder / "Extras").mkdir()
    (folder / "Extras" / "Making of.mkv").write_bytes(b"x")
    assert detect(folder) is None


def test_episodes_of_a_series_are_not_a_pack_of_movies(tmp_path):
    folder = _movies(tmp_path / "Show", names=("Show.S01E01.1080p.mkv", "Show.S01E02.1080p.mkv"))
    assert detect(folder) is None


def test_a_single_movie_file_is_not_a_collection(tmp_path):
    assert detect(_movies(tmp_path / "Alien", names=("Alien.1979.mkv",))) is None


def test_a_folder_of_roms_is_a_pack_of_games(tmp_path):
    folder = tmp_path / "SNES"
    folder.mkdir()
    for name in ("Super Mario World (USA).sfc", "F-Zero (USA).sfc"):
        (folder / name).write_bytes(b"x" * 100)
    found = detect(folder)
    assert found and found.kind is MediaKind.GAME and len(found.items) == 2


def test_a_multi_disc_game_is_one_game_not_a_pack(tmp_path):
    folder = tmp_path / "Game"
    folder.mkdir()
    for n in (1, 2):
        (folder / f"Game (Disc {n}).chd").write_bytes(b"x")
    assert detect(folder) is None


def test_spread_and_shots_per_item():
    assert spread(list(range(10)), 4) == [1, 3, 6, 8]
    assert spread([1, 2], 5) == [1, 2]
    assert shots_per_item(10, 4) == (4, 1)
    assert shots_per_item(2, 4) == (2, 2)


def test_stage_links_each_title_under_its_own_folder(tmp_path):
    library = tmp_path / "library" / "Alien (1979)"
    library.mkdir(parents=True)
    movie = library / "Alien (1979).mkv"
    movie.write_bytes(b"x" * 50)
    root = tmp_path / "stage" / "Pack"
    stage([(movie, "Alien (1979)/Alien (1979).mkv")], root)
    assert (root / "Alien (1979)" / "Alien (1979).mkv").read_bytes() == b"x" * 50


def test_the_pack_name_has_its_own_title_and_no_year_or_codecs():
    meta = MediaMetadata(kind=MediaKind.MOVIE, title="Alien Saga", year=1979, resolution="1080p", source="BluRay", video_codec="H.264", is_pack=True)
    assert build_release_name(meta) == "Alien.Saga.1080p.BluRay"


def test_the_pack_description_lists_what_it_contains_and_uses_the_persons_text():
    meta = MediaMetadata(kind=MediaKind.MOVIE, title="Alien Saga", resolution="1080p", overview="Toda la saga, remux.", is_pack=True,
                         pack_items=[PackItem(path="a.mkv", title="Alien", year=1979), PackItem(path="b.mkv", title="Aliens", year=1986)])
    text = pack_description(Release(path=Path("/x"), meta=meta, name="x", screenshot_urls=["https://i/1.png"]))
    assert "[b]Alien Saga[/b]" in text and "2 películas" in text and "[quote]Toda la saga, remux.[/quote]" in text
    assert "1. Alien (1979)" in text and "2. Aliens (1986)" in text and "[img=350]https://i/1.png[/img]" in text


def test_the_pack_description_has_a_tree_of_every_file(tmp_path):
    folder = tmp_path / "Saga"
    (folder / "Alien (1979)").mkdir(parents=True)
    (folder / "Alien (1979)" / "Alien (1979).mkv").write_bytes(b"x" * 2048)
    (folder / "Alien (1979)" / "Alien (1979).srt").write_bytes(b"x" * 10)
    (folder / "Aliens (1986).mkv").write_bytes(b"x" * 100)
    meta = MediaMetadata(kind=MediaKind.MOVIE, title="Saga", is_pack=True, pack_items=[PackItem(path="a", title="Alien")])
    text = pack_description(Release(path=folder, meta=meta, name="x"))
    assert "[spoiler=Árbol de archivos][code]Saga/" in text
    assert "├── Alien (1979)/" in text and "│   ├── Alien (1979).mkv  [2.0 KiB]" in text and "└── Aliens (1986).mkv  [100 B]" in text


def test_a_huge_tree_is_cut_and_counted(tmp_path):
    for n in range(30):
        (tmp_path / f"f{n:02}.mkv").write_bytes(b"x")
    tree = collection.file_tree(tmp_path, limit=11)
    assert len(tree.splitlines()) == 12 and tree.endswith("… y 20 más")


async def test_preparing_a_pack_of_movies_leaves_it_whole_when_nothing_moves(tmp_path, monkeypatch):
    monkeypatch.setattr("app.uploader.pipeline.stream_summary", lambda video: {"width": 1920, "height": 1080, "video_codec": "h264"})
    monkeypatch.setattr("app.uploader.pipeline.mediainfo_text", lambda video: "MEDIAINFO")
    folder = _movies(tmp_path / "Alien Saga")
    release = await UploadPipeline(work_dir=tmp_path / "work").prepare(folder)
    assert release.meta.is_pack and release.path == folder and release.meta.tmdb_id is None
    assert [i.path for i in release.meta.pack_items] == ["Alien.1979.1080p.BluRay.x264-GRP.mkv", "Aliens.1986.1080p.BluRay.x264-GRP.mkv"]
    assert release.name.startswith("Alien.Saga")


async def test_each_movie_goes_where_radarr_puts_it_and_the_pack_is_built_from_links(tmp_path, monkeypatch):
    monkeypatch.setattr("app.uploader.pipeline.stream_summary", lambda video: {"width": 1920, "height": 1080, "video_codec": "h264"})
    monkeypatch.setattr("app.uploader.pipeline.mediainfo_text", lambda video: "MEDIAINFO")
    folder = _movies(tmp_path / "Alien Saga")
    library = tmp_path / "radarr"
    calls = []

    class Tmdb:
        async def enrich(self, meta):
            return meta.model_copy(update={"tmdb_id": 100 + len(calls)})

        async def aclose(self): ...

    async def rename(path, meta, track=True):
        calls.append((path.name, meta.tmdb_id, track))
        target = library / f"{meta.title} ({meta.year})"
        target.mkdir(parents=True)
        moved = target / f"{meta.title} ({meta.year}).mkv"
        path.replace(moved)
        return moved

    pipeline = UploadPipeline(work_dir=tmp_path / "work", tmdb=Tmdb(), rename_hook=rename)       # type: ignore[arg-type]
    release = await pipeline.prepare(folder)
    assert [c[2] for c in calls] == [False, False]                                  # the job keeps pointing at the pack
    assert release.path == tmp_path / "work" / "pack" / "Alien Saga"
    assert sorted(i.path for i in release.meta.pack_items) == ["Alien (1979)/Alien (1979).mkv", "Aliens (1986)/Aliens (1986).mkv"]
    assert (release.path / "Alien (1979)" / "Alien (1979).mkv").is_file()
    assert all(i.tmdb_id for i in release.meta.pack_items)


async def test_a_movie_that_cannot_be_placed_stays_put_and_the_review_is_warned(tmp_path, monkeypatch):
    monkeypatch.setattr("app.uploader.pipeline.stream_summary", lambda video: {"width": 1920, "height": 1080})
    monkeypatch.setattr("app.uploader.pipeline.mediainfo_text", lambda video: "")
    folder = _movies(tmp_path / "Alien Saga")

    class Tmdb:
        async def enrich(self, meta):
            return meta.model_copy(update={"tmdb_id": 7})

        async def aclose(self): ...

    async def rename(path, meta, track=True):
        raise RuntimeError("Radarr no responde")

    release = await UploadPipeline(work_dir=tmp_path / "work", tmdb=Tmdb(), rename_hook=rename).prepare(folder)   # type: ignore[arg-type]
    assert release.path == folder and len(release.warnings) == 2 and "Radarr no responde" in release.warnings[0]


async def test_a_pack_goes_up_as_one_torrent_with_every_title(tmp_path):
    sent = []

    class Fake(Tracker):
        name = "FAKE"

        def announce_url(self): return "https://t.example/announce/pk"
        def source_tag(self): return "FAKE"
        async def find_duplicate(self, release): return None

        async def upload(self, release, *, anonymous=False):
            sent.append(sorted(f.name for f in Torrent.read(release.torrent_path).files))
            return TrackerResult(tracker=self.name, ok=True, url="https://t.example/1")

    folder = _movies(tmp_path / "Alien Saga")
    meta = MediaMetadata(kind=MediaKind.MOVIE, title="Alien Saga", is_pack=True, resolution="1080p")
    release = Release(path=folder, meta=meta, name="Alien.Saga.1080p")
    [result] = await UploadPipeline(work_dir=tmp_path / "work").publish(release, [Fake()])
    assert result.ok and len(sent) == 1 and len(sent[0]) == 2


def test_separate_makes_a_job_for_each_title(client, admin_headers):
    client.post("/api/settings/import", headers=admin_headers, json={"content": CONFIG})
    client.post("/api/queue/pause", headers=admin_headers)
    folder = _movies(get_settings().upload_root / "saga-separate")
    made = client.post("/api/jobs", headers=admin_headers, json={"source": str(folder), "trackers": ["T"], "dry_run": True, "series_mode": "separate"})
    assert made.status_code == 201
    ids = made.json()["children"]
    assert len(ids) == 2
    sources = sorted(client.get(f"/api/jobs/{i}", headers=admin_headers).json()["source"] for i in ids)
    assert [Path(s).name[:6] for s in sources] == ["Alien.", "Aliens"]
    assert all(client.get(f"/api/jobs/{i}", headers=admin_headers).json()["series_mode"] == "auto" for i in ids)


def test_a_pack_is_one_job_by_default_and_with_pack(client, admin_headers):
    client.post("/api/settings/import", headers=admin_headers, json={"content": CONFIG})
    client.post("/api/queue/pause", headers=admin_headers)
    folder = _movies(get_settings().upload_root / "saga-pack")
    made = client.post("/api/jobs", headers=admin_headers, json={"source": str(folder), "trackers": ["T"], "dry_run": True, "series_mode": "pack"})
    assert made.status_code == 201 and "children" not in made.json() and made.json()["source"] == str(folder)


def test_the_title_and_text_of_a_pack_are_set_in_the_review(client, admin_headers):
    from app import jobs
    from app.orm import JobStatus
    client.post("/api/settings/import", headers=admin_headers, json={"content": CONFIG})
    client.post("/api/queue/pause", headers=admin_headers)
    folder = _movies(get_settings().upload_root / "saga-review")
    job_id = client.post("/api/jobs", headers=admin_headers, json={"source": str(folder), "trackers": ["T"], "dry_run": True}).json()["id"]
    meta = MediaMetadata(kind=MediaKind.MOVIE, title="Alien Saga", is_pack=True, resolution="1080p",
                         pack_items=[PackItem(path="Alien.1979.1080p.BluRay.x264-GRP.mkv", title="Alien", year=1979)])
    jobs.update_job(job_id, status=JobStatus.AWAITING_REVIEW.value, release=Release(path=folder, meta=meta, name="Alien.Saga.1080p").model_dump(mode="json"))
    done = client.put(f"/api/jobs/{job_id}/pack", headers=admin_headers, json={"title": "Alien Colección", "overview": "La saga entera"})
    assert done.status_code == 200 and done.json()["release"]["name"] == "Alien.Colección.1080p"
    preview = client.post(f"/api/jobs/{job_id}/preview", headers=admin_headers, json={}).json()
    assert "La saga entera" in preview["base"] and "1. Alien (1979)" in preview["base"]


def test_module_exposes_what_the_pipeline_uses():
    assert collection.MIN_ITEMS == 2

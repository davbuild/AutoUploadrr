
from torf import Torrent

from app.uploader.models import MediaKind, MediaMetadata, Release, TrackerResult
from app.uploader.pipeline import UploadPipeline
from app.uploader.trackers.base import Tracker


class SeasonTracker(Tracker):
    name = "FAKE"

    def __init__(self, have=(), fail=()):
        self.have, self.fail, self.sent = set(have), set(fail), []

    def announce_url(self): return "https://t.example/announce/pk"
    def source_tag(self): return "FAKE"

    async def find_duplicate(self, release):
        return "https://t.example/old" if release.meta.season in self.have else None

    async def upload(self, release, *, anonymous=False):
        if release.meta.season in self.fail:
            return TrackerResult(tracker=self.name, ok=False, error="boom")
        files = sorted(f.name for f in Torrent.read(release.torrent_path).files)
        self.sent.append((release.meta.season, release.name, files))
        return TrackerResult(tracker=self.name, ok=True, url=f"https://t.example/{release.meta.season}")


def _show(tmp_path, seasons):
    folder = tmp_path / "Show Name"
    for season in seasons:
        for ep in (1, 2):
            f = folder / f"Show.Name.S{season:02d}E{ep:02d}.1080p.WEB-DL.H.264-GRP.mkv"
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(b"x" * 100)
    meta = MediaMetadata(kind=MediaKind.TV, title="Show Name", tmdb_id=1, season=min(seasons), season_end=max(seasons),
                         resolution="1080p", source="WEB-DL")
    return Release(path=folder, meta=meta, name="Show.Name.S01-S03.1080p.WEB-DL")


def _pipeline(tmp_path):
    return UploadPipeline(work_dir=tmp_path / "work")


async def test_each_season_goes_up_as_its_own_torrent_with_only_its_episodes(tmp_path):
    tracker = SeasonTracker()
    [result] = await _pipeline(tmp_path).publish(_show(tmp_path, [1, 2, 3]), [tracker])
    assert result.ok and result.url.split() == ["https://t.example/1", "https://t.example/2", "https://t.example/3"]
    assert [(s, n.startswith(f"Show.Name.S0{s}.")) for s, n, _ in tracker.sent] == [(1, True), (2, True), (3, True)]
    assert tracker.sent[1][2] == ["Show.Name.S02E01.1080p.WEB-DL.H.264-GRP.mkv", "Show.Name.S02E02.1080p.WEB-DL.H.264-GRP.mkv"]


async def test_a_retry_skips_the_seasons_the_tracker_already_has(tmp_path):
    tracker = SeasonTracker(have={1, 2})
    [result] = await _pipeline(tmp_path).publish(_show(tmp_path, [1, 2, 3]), [tracker])
    assert result.ok and [s for s, _, _ in tracker.sent] == [3]


async def test_a_failed_season_fails_the_tracker_and_names_the_season(tmp_path):
    tracker = SeasonTracker(fail={2})
    [result] = await _pipeline(tmp_path).publish(_show(tmp_path, [1, 2]), [tracker])
    assert not result.ok and result.error == "temporada 2: boom" and [s for s, _, _ in tracker.sent] == [1]


async def test_every_season_already_there_is_a_duplicate(tmp_path):
    [result] = await _pipeline(tmp_path).publish(_show(tmp_path, [1, 2]), [SeasonTracker(have={1, 2})])
    assert not result.ok and result.error.startswith("duplicado:")


async def test_a_single_season_is_still_one_torrent(tmp_path):
    tracker = SeasonTracker()
    release = _show(tmp_path, [1]).model_copy(update={"name": "Show.Name.S01.1080p.WEB-DL"})
    [result] = await _pipeline(tmp_path).publish(release, [tracker])
    assert result.ok and [s for s, _, _ in tracker.sent] == [1] and tracker.sent[0][1] == "Show.Name.S01.1080p.WEB-DL"


async def test_pack_mode_sends_every_season_in_one_torrent(tmp_path):
    tracker = SeasonTracker()
    [result] = await _pipeline(tmp_path).publish(_show(tmp_path, [1, 2]), [tracker], series_mode="pack")
    assert result.ok and len(tracker.sent) == 1 and len(tracker.sent[0][2]) == 4 and tracker.sent[0][1] == "Show.Name.S01-S03.1080p.WEB-DL"


async def test_seasons_mode_splits_a_multi_season_folder(tmp_path):
    tracker = SeasonTracker()
    await _pipeline(tmp_path).publish(_show(tmp_path, [1, 2]), [tracker], series_mode="seasons")
    assert [s for s, _, _ in tracker.sent] == [1, 2]


async def test_episodes_mode_sends_one_torrent_per_episode(tmp_path):
    tracker = SeasonTracker()
    [result] = await _pipeline(tmp_path).publish(_show(tmp_path, [1]), [tracker], series_mode="episodes")
    assert result.ok and len(tracker.sent) == 2
    assert [n.split(".")[2] for _, n, _ in tracker.sent] == ["S01E01", "S01E02"]
    assert [len(files) for _, _, files in tracker.sent] == [1, 1]


async def test_episodes_mode_names_the_failing_episode(tmp_path):
    tracker = SeasonTracker(fail={1})
    [result] = await _pipeline(tmp_path).publish(_show(tmp_path, [1]), [tracker], series_mode="episodes")
    assert not result.ok and result.error.startswith("episodio S01E01: boom; episodio S01E02: boom")

import shutil
import subprocess

import pytest

from app.uploader import screenshots
from app.uploader.mediainfo import hdr_kind
from app.uploader.screenshots import BadTime, ScreenshotError, clock, parse_times, take_screenshots, tonemap_filter

needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")


def _video(path, *, hdr=None, seconds=10):
    trc = {"PQ": "smpte2084", "HLG": "arib-std-b67"}.get(hdr)
    # setparams stamps the frames: without it the encoder ignores -color_trc and the file is not really tagged as HDR
    vf = f"format=yuv420p10le,setparams=color_primaries=bt2020:color_trc={trc}:colorspace=bt2020nc" if trc else "format=yuv420p"
    subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i", f"testsrc=duration={seconds}:size=320x240:rate=10",
                    "-vf", vf, "-c:v", "libx264", str(path)], check=True, capture_output=True)
    return path


def _has_zscale() -> bool:
    out = subprocess.run(["ffmpeg", "-hide_banner", "-filters"], capture_output=True, text=True).stdout
    return " zscale " in out and " tonemap " in out


# ---- instants -----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text, expected", [
    ("90", [90.0]), ("1:30", [90.0]), ("1:02:03", [3723.0]), ("1:02:03.5", [3723.5]), ("0:05, 10 ; 1:00", [5.0, 10.0, 60.0]),
    ("", []), (" , ,", []), ("12.5", [12.5]),
])
def test_instants_are_read_as_seconds_or_clock_times(text, expected):
    assert parse_times(text) == expected


@pytest.mark.parametrize("text", ["abc", "1:2:3:4", "1:75", "-5", "1::2", "5m", "nan", "inf", "0:-1", "1:60"])
def test_bad_instants_are_refused_with_the_text_that_failed(text):
    with pytest.raises(ValueError, match="no es un instante válido"):
        parse_times(text)


def test_clock_formatting():
    assert (clock(5), clock(65), clock(3725)) == ("0:05", "1:05", "1:02:05")


def test_the_tonemap_filter_names_the_input_so_untagged_files_work():
    assert "tin=smpte2084" in tonemap_filter("PQ") and "tin=arib-std-b67" in tonemap_filter("HLG")
    assert tonemap_filter("PQ").endswith("format=yuv420p") and "tonemap=tonemap=hable" in tonemap_filter("PQ")


# ---- real frames ----------------------------------------------------------------------------------------------

@needs_ffmpeg
def test_frames_at_chosen_instants(tmp_path):
    video = _video(tmp_path / "a.mkv")
    shots = take_screenshots(video, tmp_path / "out", times=[7.0, 2.5, 5.0])
    assert [s.name for s in shots] == ["shot_01.png", "shot_02.png", "shot_03.png"] and all(s.stat().st_size > 0 for s in shots)


@needs_ffmpeg
def test_an_instant_outside_the_video_is_a_bad_request_not_an_ffmpeg_failure(tmp_path):
    video = _video(tmp_path / "a.mkv")
    with pytest.raises(BadTime) as caught:
        take_screenshots(video, tmp_path / "out", times=[3.0, 99.0])
    assert "1:39" in str(caught.value) and "0:10" in str(caught.value)
    assert isinstance(caught.value, ScreenshotError) and isinstance(caught.value, ValueError)


@needs_ffmpeg
def test_without_instants_frames_are_spread_through_the_video(tmp_path):
    shots = take_screenshots(_video(tmp_path / "a.mkv"), tmp_path / "out", 3)
    assert len(shots) == 3


@needs_ffmpeg
def test_sdr_video_is_never_tonemapped(tmp_path):
    notes = []
    video = _video(tmp_path / "a.mkv")
    assert hdr_kind(video) is None
    take_screenshots(video, tmp_path / "out", 2, on_note=notes.append)
    assert notes == []


@needs_ffmpeg
@pytest.mark.parametrize("kind", ["PQ", "HLG"])
def test_hdr_is_detected(tmp_path, kind):
    assert hdr_kind(_video(tmp_path / "h.mkv", hdr=kind)) == kind


@needs_ffmpeg
@pytest.mark.skipif(not _has_zscale() if shutil.which("ffmpeg") else True, reason="this ffmpeg has no zscale/tonemap")
@pytest.mark.parametrize("kind", ["PQ", "HLG"])
def test_hdr_frames_are_tonemapped_and_say_so(tmp_path, kind):
    notes = []
    shots = take_screenshots(_video(tmp_path / "h.mkv", hdr=kind), tmp_path / "out", 2, on_note=notes.append)
    assert len(shots) == 2 and all(s.stat().st_size > 0 for s in shots)
    assert notes == [f"Vídeo HDR ({kind}): las capturas se convirtieron a SDR con tone-mapping"]


@needs_ffmpeg
def test_tonemapping_can_be_switched_off(tmp_path):
    notes = []
    video = _video(tmp_path / "h.mkv", hdr="PQ")
    plain = take_screenshots(video, tmp_path / "plain", 1, tonemap=False, on_note=notes.append)[0].read_bytes()
    assert notes == []
    if _has_zscale():                                   # and with it on, the picture really is different
        assert take_screenshots(video, tmp_path / "mapped", 1)[0].read_bytes() != plain


@needs_ffmpeg
def test_when_ffmpeg_cannot_tonemap_the_plain_frame_is_taken_and_the_user_told(tmp_path, monkeypatch):
    monkeypatch.setitem(screenshots._TONEMAP, "PQ", "nosuchfilter=x=1")          # a build without zscale
    notes = []
    shots = take_screenshots(_video(tmp_path / "h.mkv", hdr="PQ"), tmp_path / "out", 3, on_note=notes.append)
    assert len(shots) == 3 and all(s.stat().st_size > 0 for s in shots)
    assert len(notes) == 1 and notes[0].startswith("Este ffmpeg no pudo aplicar el tone-mapping HDR")   # said once, not per frame


# ---- settings and the review endpoint -------------------------------------------------------------------------

def test_the_tonemap_setting_defaults_on(client, admin_headers):
    assert client.get("/api/settings", headers=admin_headers).json()["screenshot_tonemap"] is True
    assert client.put("/api/settings/general", headers=admin_headers, json={"screenshot_tonemap": False}).json()["screenshot_tonemap"] is False
    assert client.put("/api/settings/general", headers=admin_headers, json={"screenshots": 5}).json()["screenshot_tonemap"] is False


class _Host:
    async def upload(self, image):
        return f"https://img.example/{image.name}"

    async def aclose(self):
        pass


@needs_ffmpeg
def test_new_screenshots_at_chosen_instants_from_the_review_screen(client, admin_headers, monkeypatch, tmp_path):
    from app import jobs as jobs_db
    from app.orm import JobStatus

    video = _video(tmp_path / "Some.Movie.2020.1080p.WEB-DL.H.264-GRP.mkv")
    client.post("/api/settings/import", headers=admin_headers, json={"content": "config = {'TRACKERS': {'T': {'announce_url': 'https://t.example/a/pk', 'api_key': 'k'}}}"})
    client.put("/api/settings/general", headers=admin_headers, json={"image_hosts": [{"kind": "imgbb", "api_key": "hostkey"}]})
    monkeypatch.setattr("app.api.review.FallbackHost", lambda hosts: _Host())
    me = client.get("/api/auth/me", headers=admin_headers).json()["id"]
    from app.db import session_scope
    from app.orm import Job
    from app.uploader.models import MediaKind, MediaMetadata, Release

    release = Release(path=video, meta=MediaMetadata(kind=MediaKind.MOVIE, title="Some Movie", year=2020), name="Some.Movie.2020",
                      screenshot_urls=["https://old.example/1.png"])
    with session_scope() as db:
        job = Job(created_by=me, source=str(video), trackers=["T"], status=JobStatus.AWAITING_REVIEW.value,
                  output_path=str(video), release=release.model_dump(mode="json"))
        db.add(job)
        db.flush()
        job_id = job.id

    ok = client.post(f"/api/jobs/{job_id}/screenshots", headers=admin_headers, json={"times": "0:02, 5, 0:08"})
    assert ok.status_code == 200, ok.text
    assert [u.rsplit("/", 1)[1] for u in ok.json()["release"]["screenshot_urls"]] == ["shot_01.png", "shot_02.png", "shot_03.png"]

    late = client.post(f"/api/jobs/{job_id}/screenshots", headers=admin_headers, json={"times": "2:00"})
    assert late.status_code == 422 and "no está dentro del vídeo" in late.json()["detail"]
    junk = client.post(f"/api/jobs/{job_id}/screenshots", headers=admin_headers, json={"times": "soon"})
    assert junk.status_code == 422 and "no es un instante válido" in junk.json()["detail"]
    many = client.post(f"/api/jobs/{job_id}/screenshots", headers=admin_headers, json={"times": ",".join(str(i) for i in range(13))})
    assert many.status_code == 422 and "entre 1 y 12" in many.json()["detail"]
    assert jobs_db.get_job(job_id).release["screenshot_urls"][0].endswith("shot_01.png")             # failures changed nothing

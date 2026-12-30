import pytest

from app import jobs
from app.orm import JobStatus
from app.uploader.description import (
    PLACEHOLDERS,
    base_description,
    default_description,
    final_description,
    render_template,
    unknown_placeholders,
)
from app.uploader.models import MediaKind, MediaMetadata, Release
from app.uploader.trackers.unit3d import Unit3dConfig, describe_for

BASE = "config = {'TRACKERS': {'EMU': {'announce_url': 'https://emu.example/a/pk', 'api_key': 'k'}, 'NOBS': {'announce_url': 'https://nobs.example/a/pk', 'api_key': 'k'}}}"


def _release(**meta) -> Release:
    fields = dict(kind=MediaKind.MOVIE, title="Big Buck Bunny", year=2008, resolution="1080p", source="WEB-DL", release_type="WEB-DL",
                  video_codec="H.264", audio_codec="AAC", audio_channels="2.0", release_group="GRP", tmdb_id=10378, imdb_id=1254207,
                  overview="A giant rabbit.", poster_url="https://img/p.jpg", trailer_url="https://youtu.be/SbP_OKg3rFs")
    fields.update(meta)
    return Release(path="/media/x.mkv", name="Big.Buck.Bunny.2008.1080p.WEB-DL.H.264-GRP", meta=MediaMetadata(**fields),
                   screenshot_urls=["https://img/1.png", "https://img/2.png"], screenshot_width=300)


def _cfg(**kw) -> Unit3dConfig:
    return Unit3dConfig(name="EMU", base_url="https://emu.example", api_key="k", announce_url="https://emu.example/a/pk", **kw)


# ---- the engine ---------------------------------------------------------------------------------------------------------

def test_known_placeholders_are_filled():
    out = render_template("{title} ({year}) - {resolution} {source} {video_codec}/{audio_codec} {audio_channels} by {group}", _release())
    assert out == "Big Buck Bunny (2008) - 1080p WEB-DL H.264/AAC 2.0 by GRP"


def test_links_ids_and_blocks():
    out = render_template("{tmdb_url}\n{imdb_url}\n{imdb_id}\n{tmdb_id}\n{poster}\n{trailer}\n{screenshots}", _release())
    lines = out.splitlines()
    assert lines[:4] == ["https://www.themoviedb.org/movie/10378", "https://www.imdb.com/title/tt1254207/", "tt1254207", "10378"]
    assert "[center][img=300]https://img/p.jpg[/img][/center]" in out and "[center][youtube]SbP_OKg3rFs[/youtube][/center]" in out
    assert "[url=https://img/1.png][img=300]https://img/1.png[/img][/url]" in out


def test_tv_links_point_to_the_tv_section_and_show_season_and_episode():
    out = render_template("{tmdb_url} S{season}E{episode}", _release(kind=MediaKind.TV, season=2, episode=5))
    assert out == "https://www.themoviedb.org/tv/10378 S2E5"


def test_empty_values_close_their_gaps():
    release = _release(trailer_url=None, poster_url=None, imdb_id=None, overview=None)
    out = render_template("{poster}\n\n{overview}\n\n{trailer}\n\nIMDb: {imdb_url}\n\n{screenshots}", release)
    assert "\n\n\n" not in out and out.startswith("IMDb:") and "[b]Trailer[/b]" not in out


def test_unknown_placeholders_are_left_as_typed_and_nothing_is_evaluated():
    out = render_template("{nope} {title.__class__} {0} {__import__} {title}", _release())
    assert out == "{nope} {title.__class__} {0} {__import__} Big Buck Bunny"


def test_braces_that_are_not_placeholders_survive_and_trailing_spaces_go():
    assert render_template("a {} b {{title}}   \n[b]{title}[/b]   ", _release()) == "a {} b {Big Buck Bunny}\n[b]Big Buck Bunny[/b]"


def test_unknown_placeholder_detection():
    assert unknown_placeholders("{title} {oops} {oops} {nope}") == ["oops", "nope"]
    assert unknown_placeholders("plain text") == [] and unknown_placeholders("{title}{year}") == []


def test_every_documented_placeholder_renders():
    template = " ".join("{" + name + "}" for name in PLACEHOLDERS)
    out = render_template(template, _release())
    assert "{" not in out


# ---- which text wins -----------------------------------------------------------------------------------------------------

def test_no_template_keeps_the_built_in_layout():
    release = _release()
    assert default_description(release) == default_description(release, "")
    assert default_description(release).startswith("A giant rabbit.")


def test_precedence_override_then_shared_then_template_then_built_in():
    release = _release()
    assert base_description(release, "EMU", "T {title}") == "T Big Buck Bunny"
    shared = release.model_copy(update={"description": "shared text"})
    assert base_description(shared, "EMU", "T {title}") == "shared text"
    own = shared.model_copy(update={"description_overrides": {"EMU": "own text"}})
    assert base_description(own, "EMU", "T {title}") == "own text" and base_description(own, "NOBS", "T {title}") == "shared text"


def test_the_signature_still_goes_after_a_template():
    assert final_description(_release(), "SIG", tracker="EMU", template="Hello {title}") == "Hello Big Buck Bunny\n\nSIG"


def test_a_tracker_uses_its_own_template_and_the_global_one_fills_in_for_the_rest():
    from app.settings_store import AppSettings

    settings = AppSettings(trackers=[_cfg(description_template="OWN {title}"), _cfg().model_copy(update={"name": "NOBS"})], description_template="GLOBAL {year}")
    release = _release()
    assert describe_for(settings.effective_tracker("EMU"), release, False) == "OWN Big Buck Bunny"
    assert describe_for(settings.effective_tracker("NOBS"), release, False) == "GLOBAL 2008"
    assert describe_for(AppSettings(trackers=[_cfg()]).effective_tracker("EMU"), release, False).startswith("A giant rabbit.")   # built-in


def test_a_blank_tracker_template_counts_as_none():
    from app.settings_store import AppSettings

    settings = AppSettings(trackers=[_cfg(description_template="   \n ")], description_template="GLOBAL {year}")
    assert describe_for(settings.effective_tracker("EMU"), _release(), False) == "GLOBAL 2008"


# ---- through the API -----------------------------------------------------------------------------------------------------

def test_templates_are_saved_shown_and_validated(client, admin_headers):
    client.post("/api/settings/import", headers=admin_headers, json={"content": BASE})
    saved = client.put("/api/settings/general", headers=admin_headers, json={"description_template": "[b]{title}[/b]"})
    assert saved.status_code == 200 and saved.json()["description_template"] == "[b]{title}[/b]"
    assert "title" in saved.json()["description_placeholders"]
    bad = client.put("/api/settings/general", headers=admin_headers, json={"description_template": "{title} {oops}"})
    assert bad.status_code == 422 and "{oops}" in bad.json()["detail"] and "{title}" in bad.json()["detail"]
    assert client.get("/api/settings", headers=admin_headers).json()["description_template"] == "[b]{title}[/b]"       # unchanged
    assert client.put("/api/settings/general", headers=admin_headers, json={"screenshots": 3}).json()["description_template"] == "[b]{title}[/b]"
    too_long = client.put("/api/settings/general", headers=admin_headers, json={"description_template": "x" * 10_001})
    assert too_long.status_code == 422


def test_a_tracker_template_through_the_api(client, admin_headers):
    body = {"base_url": "https://emu.example", "api_key": "k", "announce_url": "https://emu.example/a/pk"}
    assert client.put("/api/settings/trackers/EMU", headers=admin_headers, json={**body, "description_template": "{oops}"}).status_code == 422
    assert client.put("/api/settings/trackers/EMU", headers=admin_headers, json={**body, "description_template": "{title} ({year})"}).status_code == 200
    assert client.get("/api/settings/trackers/EMU", headers=admin_headers).json()["description_template"] == "{title} ({year})"
    client.put("/api/settings/trackers/EMU", headers=admin_headers, json={**body, "min_screenshots": 2})
    assert client.get("/api/settings/trackers/EMU", headers=admin_headers).json()["description_template"] == "{title} ({year})"   # kept


def test_the_review_preview_uses_the_templates(client, admin_headers):
    client.post("/api/settings/import", headers=admin_headers, json={"content": BASE})
    client.post("/api/queue/pause", headers=admin_headers)
    client.put("/api/settings/general", headers=admin_headers, json={"description_template": "GLOBAL {title}"})
    body = {"base_url": "https://emu.example", "api_key": "k", "announce_url": "https://emu.example/a/pk"}
    client.put("/api/settings/trackers/EMU", headers=admin_headers, json={**body, "description_template": "EMU {year}"})
    release = _release()
    job_id = jobs.new_job(created_by=1, source="/media/x.mkv", trackers=["EMU", "NOBS"])
    jobs.update_job(job_id, status=JobStatus.AWAITING_REVIEW.value, release=release.model_dump(mode="json"))
    out = client.post(f"/api/jobs/{job_id}/preview", headers=admin_headers, json={}).json()
    by_name = {t["name"]: t for t in out["trackers"]}
    assert by_name["EMU"]["bbcode"].startswith("EMU 2008") and by_name["NOBS"]["bbcode"].startswith("GLOBAL Big Buck Bunny")
    assert out["base"] == "GLOBAL Big Buck Bunny" and out["generated"] == "GLOBAL Big Buck Bunny"
    assert by_name["EMU"]["base"] == "EMU 2008"
    typed = client.post(f"/api/jobs/{job_id}/preview", headers=admin_headers, json={"description": "typed by hand"}).json()
    assert {t["name"]: t["bbcode"] for t in typed["trackers"]} == {"EMU": "typed by hand", "NOBS": "typed by hand"}


@pytest.mark.parametrize("text", ["", "   "])
def test_an_empty_template_means_none(text):
    assert default_description(_release(), text).startswith("A giant rabbit.")

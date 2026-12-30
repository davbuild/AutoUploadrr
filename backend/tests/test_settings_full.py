from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import httpx
import pytest
import respx

from app.settings_store import AppSettings
from app.uploader.config_import import import_config
from app.uploader.description import default_description, trailer_block
from app.uploader.models import MediaKind, MediaMetadata, Release
from app.uploader.pipeline import UploadPipeline
from app.uploader.qbit import QbitConfig, seed_torrent
from app.uploader.tmdb import _trailer_url
from app.uploader.trackers.unit3d import Unit3dConfig, Unit3dTracker, is_duplicate, pick_signature
from tests.test_api import CONFIG_TEXT


def _tracker(**kw) -> Unit3dConfig:
    return Unit3dConfig(name="T", base_url="https://t.example", api_key="k", announce_url="https://t.example/a/p", **kw)


# ---- signatures, anonymity, personal release -------------------------------------------------

@pytest.mark.parametrize(
    "kw, anonymous, expected",
    [
        ({}, False, "SIG"),
        ({}, True, "ANON"),
        ({"personal_release": True}, False, "PR"),
        ({"personal_release": True}, True, "ANONPR"),
        ({"anon": True}, False, "ANON"),                                  # tracker default forces anonymous
        ({"personal_release": True, "pr_signature": ""}, False, "SIG"),   # missing PR signature falls back
    ],
)
def test_pick_signature(kw, anonymous, expected):
    base = dict(signature="SIG", anon_signature="ANON", pr_signature="PR", anon_pr_signature="ANONPR")
    assert pick_signature(_tracker(**{**base, **kw}), anonymous) == expected


def test_global_signatures_replace_the_trackers_own_and_duplicate_rules_are_injected():
    s = AppSettings(trackers=[_tracker(signature="own")], use_global_sigs=True, global_sig="global",
                    dupe_similarity=80, size_tolerance=2)
    eff = s.effective_tracker("T")
    assert (eff.signature, eff.dupe_similarity, eff.size_tolerance) == ("global", 80, 2)
    assert s.tracker("T").signature == "own"  # what the settings screen edits is untouched
    s.use_global_sigs = False
    assert s.effective_tracker("T").signature == "own"
    assert s.effective_tracker("NOPE") is None


# ---- duplicates: similarity and size ----------------------------------------------------------

def _item(name, size=None):
    return {"attributes": {"name": name, "size": size, "details_link": "https://x/1"}}


def test_similarity_threshold():
    exact = _tracker(dupe_similarity=100)
    assert is_duplicate(exact, "Movie.2020.1080p.WEB-DL", 0, _item("movie 2020 1080p web-dl"))  # punctuation/case ignored
    assert not is_duplicate(exact, "Movie.2020.1080p.WEB-DL", 0, _item("Movie.2020.1080p.WEB-DL-GRP"))
    loose = _tracker(dupe_similarity=80)
    assert is_duplicate(loose, "Movie.2020.1080p.WEB-DL", 0, _item("Movie.2020.1080p.WEB-DL-GRP"))
    assert not is_duplicate(loose, "Movie.2020.1080p.WEB-DL", 0, _item("Completely.Different.Thing.1999"))


def test_same_tmdb_type_and_resolution_is_a_duplicate_whatever_the_name():
    from app.uploader.trackers.unit3d import same_slot
    cfg = _tracker()
    meta = MediaMetadata(kind=MediaKind.MOVIE, title="Clue", tmdb_id=1, resolution="1080p", release_type="WEB-DL", source="WEB-DL")
    theirs = {"attributes": {"name": "El Juego De La Sospecha (1985) WEB-DL 1080p Castellano", "type": "WEB-DL", "resolution": "1080p"}}
    assert same_slot(cfg, meta, theirs)
    assert not same_slot(cfg, meta, {"attributes": {"type": "WEBRip", "resolution": "1080p"}})
    assert not same_slot(cfg, meta, {"attributes": {"type": "WEB-DL", "resolution": "720p"}})
    episode = meta.model_copy(update={"season": 1, "episode": 2})
    assert not same_slot(cfg, episode, {"attributes": {"type": "WEB-DL", "resolution": "1080p", "season_number": 1, "episode_number": 3}})
    assert same_slot(cfg, episode, {"attributes": {"type": "WEB-DL", "resolution": "1080p", "season_number": 1, "episode_number": 2}})


def test_size_tolerance_catches_a_renamed_copy():
    cfg = _tracker(dupe_similarity=100, size_tolerance=1)
    assert is_duplicate(cfg, "Some.Name", 1_000_000_000, _item("Other.Name", 1_005_000_000))   # 0.5 % apart
    assert not is_duplicate(cfg, "Some.Name", 1_000_000_000, _item("Other.Name", 1_200_000_000))
    assert not is_duplicate(_tracker(size_tolerance=0), "Some.Name", 1_000_000_000, _item("Other.Name", 1_000_000_000))
    assert not is_duplicate(cfg, "Some.Name", 0, _item("Other.Name", 1_000))  # unknown size never matches


# ---- description: width and trailer -------------------------------------------------------------

def test_description_uses_configured_width_and_trailer():
    meta = MediaMetadata(kind=MediaKind.MOVIE, title="M", overview="Plot.", trailer_url="https://www.youtube.com/watch?v=abc123")
    release = Release(path=Path("/x"), meta=meta, name="M", screenshot_urls=["https://i/1.png"], screenshot_width=600)
    text = default_description(release)
    assert "[img=600]https://i/1.png[/img]" in text and "[img=350]" not in text
    assert "[center][youtube]abc123[/youtube][/center]" in text
    assert text.index("Plot.") < text.index("[youtube]") < text.index("[img=600]")


def test_trailer_block_is_a_youtube_video_for_every_youtube_address():
    for url in ("https://www.youtube.com/watch?v=SbP_OKg3rFs", "https://youtu.be/SbP_OKg3rFs", "https://www.youtube.com/watch?feature=x&v=SbP_OKg3rFs",
                "https://www.youtube.com/embed/SbP_OKg3rFs"):
        assert trailer_block(url) == "[center][youtube]SbP_OKg3rFs[/youtube][/center]"
    assert trailer_block("https://vimeo.com/123") == "[center][url=https://vimeo.com/123][b]Trailer[/b][/url][/center]"
    assert trailer_block(None) == "" and trailer_block("") == ""


def test_trailer_pick_prefers_official_youtube():
    videos = {"results": [
        {"site": "Vimeo", "type": "Trailer", "key": "v", "official": True},
        {"site": "YouTube", "type": "Teaser", "key": "t", "official": True},
        {"site": "YouTube", "type": "Trailer", "key": "unofficial", "official": False, "iso_639_1": "es"},
        {"site": "YouTube", "type": "Trailer", "key": "official", "official": True, "iso_639_1": "fr"},
    ]}
    assert _trailer_url(videos) == "https://www.youtube.com/watch?v=official"
    assert _trailer_url({"results": []}) is None and _trailer_url(None) is None


# ---- qBittorrent options ---------------------------------------------------------------------

def test_qbit_gets_layout_and_certificate_options(tmp_path):
    torrent = tmp_path / "x.torrent"
    torrent.write_bytes(b"d4:infod4:name1:xee")
    client = MagicMock()
    client.__enter__.return_value = client
    client.torrents_add.return_value = SimpleNamespace(success_count=1, failure_count=0)
    with patch("app.uploader.qbit.qbittorrentapi.Client", return_value=client) as factory:
        seed_torrent(QbitConfig(host="https://q", verify_certificate=False, content_layout="NoSubfolder"), torrent, tmp_path)
    assert factory.call_args.kwargs["VERIFY_WEBUI_CERTIFICATE"] is False
    assert client.torrents_add.call_args.kwargs["content_layout"] == "NoSubfolder"


def test_qbit_adds_active_unless_asked_to_pause(tmp_path):
    torrent = tmp_path / "x.torrent"
    torrent.write_bytes(b"d4:infod4:name1:xee")
    client = MagicMock()
    client.__enter__.return_value = client
    client.torrents_add.return_value = SimpleNamespace(success_count=1, failure_count=0)
    with patch("app.uploader.qbit.qbittorrentapi.Client", return_value=client):
        seed_torrent(QbitConfig(), torrent, tmp_path)
        seed_torrent(QbitConfig(start_paused=True), torrent, tmp_path)
    first, second = (c.kwargs for c in client.torrents_add.call_args_list)
    assert first["is_paused"] is False and first["is_stopped"] is False
    assert second["is_paused"] is True and second["is_stopped"] is True


@respx.mock
async def test_torrent_copy_goes_to_the_storage_folder_and_never_fails_the_upload(tmp_path):
    respx.get("https://t.example/api/torrents/filter").mock(return_value=httpx.Response(200, json={"data": []}))
    respx.post("https://t.example/api/torrents/upload").mock(
        return_value=httpx.Response(200, json={"success": True, "data": "https://t.example/t/1"}))
    content = tmp_path / "M.mkv"
    content.write_bytes(b"x" * 20_000)
    meta = MediaMetadata(kind=MediaKind.MOVIE, title="M", tmdb_id=1, resolution="1080p", source="WEB-DL")
    release = Release(path=content, meta=meta, name="M")

    keep = tmp_path / "backup"
    pipeline = UploadPipeline(work_dir=tmp_path / "w", qbit=QbitConfig(torrent_storage_dir=str(keep)))
    with patch("app.uploader.pipeline.seed_torrent"):
        assert (await pipeline.publish(release, [Unit3dTracker(_tracker())]))[0].ok
    assert [p.name for p in keep.glob("*.torrent")] == ["M.T.torrent"]

    blocked = tmp_path / "file-not-folder"
    blocked.write_text("x")
    pipeline = UploadPipeline(work_dir=tmp_path / "w2", qbit=QbitConfig(torrent_storage_dir=str(blocked / "sub")))
    with patch("app.uploader.pipeline.seed_torrent"):
        assert (await pipeline.publish(release, [Unit3dTracker(_tracker())]))[0].ok  # copy failed, upload still ok


# ---- import ----------------------------------------------------------------------------------

FULL = {
    "DEFAULT": {"tmdb_api": "x" * 32, "screens": "10", "img_size": "600", "add_trailer": True,
                "use_global_sigs": "true", "global_sig": "GS", "global_anon_sig": "GA",
                "global_pr_sig": "GP", "global_anon_pr_sig": "GAP",
                "add_logo": False, "imdb_api": "IMDB_API", "inline_imgs": 3, "optimize_images": True},
    "AUTO": {"dupe_similarity": 80, "size_tolerance": 1, "delay": 0, "description_folder": None},
    "DISCORD": {"discord_bot_token": ""},
    "TORRENT_CLIENTS": {"qbit": {"torrent_client": "qbit"}, "deluge": {"torrent_client": "deluge"}},
    "qbit": {"qbit_url": "http://10.0.0.5", "qbit_port": "8080", "qbit_user": "u", "qbit_pass": "p",
             "VERIFY_WEBUI_CERTIFICATE": False, "content_layout": "Original", "torrent_storage_dir": "/app/x"},
    "TRACKERS": {"default_trackers": "GOOD, MISSING",
                 "GOOD": {"announce_url": "https://good.example/announce/abc", "api_key": "real-key", "anon": True,
                          "signature": "S", "pr_signature": "P", "anon_pr_signature": "AP"}},
}


def test_import_reads_every_supported_option_and_reports_the_rest():
    out = import_config(FULL)
    assert out.globals == {
        "screenshots": 10, "screenshot_width": 600, "add_trailer": True, "screenshot_optimize": True, "use_global_sigs": True,
        "dupe_similarity": 80, "size_tolerance": 1.0,
        "global_sig": "GS", "global_anon_sig": "GA", "global_pr_sig": "GP", "global_anon_pr_sig": "GAP",
    }
    assert out.qbit.content_layout == "Original" and out.qbit.verify_certificate is False
    assert out.qbit.torrent_storage_dir is None  # a foreign path is never imported
    good = out.trackers[0]
    assert (good.anon, good.pr_signature, good.anon_pr_signature) == (True, "P", "AP")
    for name in ("DEFAULT.add_logo", "DEFAULT.imdb_api", "DEFAULT.inline_imgs",
                 "AUTO.delay", "TORRENT_CLIENTS.deluge"):
        assert name in out.ignored, name
    assert not any("DISCORD" in i for i in out.ignored)  # notifications go through Telegram; Discord is not offered
    assert any("torrent_storage_dir" in i for i in out.ignored)


def test_garbage_values_in_the_config_are_dropped_not_fatal():
    out = import_config({"DEFAULT": {"screens": "lots", "img_size": 99999, "add_trailer": "maybe"}, "AUTO": {"dupe_similarity": 3}})
    assert out.globals == {"screenshot_width": 1200, "dupe_similarity": 50}  # clamped; unparsable ones omitted


# ---- settings API ------------------------------------------------------------------------------

def _import(client, headers):
    client.post("/api/settings/import", headers=headers, json={"content": CONFIG_TEXT})


def test_general_settings_roundtrip_and_partial_updates(client, admin_headers):
    _import(client, admin_headers)
    body = {
        "screenshots": 6, "screenshot_width": 500, "add_trailer": True, "dupe_similarity": 85, "size_tolerance": 2.5,
        "use_global_sigs": True, "global_sig": "G", "global_anon_sig": "GA", "global_pr_sig": "GP", "global_anon_pr_sig": "GAP",
        "default_trackers": ["FAKE"],
        "qbit": {"host": "https://q.example", "port": 8443, "username": "u", "password": "secret-pass",
                 "category": "aur", "tags": ["a"], "verify_certificate": False, "content_layout": "Subfolder",
                 "torrent_storage_dir": "/data/torrents"},
    }
    view = client.put("/api/settings/general", headers=admin_headers, json=body).json()
    for key in ("screenshots", "screenshot_width", "add_trailer", "dupe_similarity", "size_tolerance",
                "use_global_sigs", "global_sig", "default_trackers"):
        assert view[key] == body[key], key
    assert view["qbit"]["verify_certificate"] is False and view["qbit"]["content_layout"] == "Subfolder"
    assert view["qbit"]["password_set"] is True
    assert "secret-pass" not in client.get("/api/settings", headers=admin_headers).text

    # an update that mentions only one field leaves all the others (and the stored password) alone
    again = client.put("/api/settings/general", headers=admin_headers, json={"screenshots": 3}).json()
    assert again["screenshots"] == 3 and again["screenshot_width"] == 500 and again["global_sig"] == "G"
    kept = client.put("/api/settings/general", headers=admin_headers,
                      json={"qbit": {"host": "https://q.example", "port": 8443, "username": "u"}}).json()
    assert kept["qbit"]["password_set"] is True

    assert client.get("/api/trackers/default", headers=admin_headers).json() == ["FAKE"]


def test_general_settings_validation(client, admin_headers):
    _import(client, admin_headers)
    for bad in ({"screenshot_width": 5}, {"dupe_similarity": 10}, {"size_tolerance": 99}, {"screenshots": 50},
                {"default_trackers": ["NOPE"]}, {"qbit": {"host": "h", "port": 0}},
                {"qbit": {"host": "h", "port": 1, "content_layout": "Weird"}}):
        assert client.put("/api/settings/general", headers=admin_headers, json=bad).status_code == 422, bad


def test_deleting_a_tracker_removes_it_from_the_defaults(client, admin_headers):
    _import(client, admin_headers)
    client.put("/api/settings/general", headers=admin_headers, json={"default_trackers": ["FAKE"]})
    assert client.delete("/api/settings/trackers/FAKE", headers=admin_headers).status_code == 204
    assert client.get("/api/trackers/default", headers=admin_headers).json() == []


def test_tracker_detail_and_full_edit(client, admin_headers):
    _import(client, admin_headers)
    detail = client.get("/api/settings/trackers/FAKE", headers=admin_headers).json()
    assert detail["signature"] == "[center]seed[/center]" and detail["api_key_set"] is True
    assert "secret-api-key-123" not in str(detail) and "secretpasskey" not in str(detail)
    assert client.get("/api/settings/trackers/NOPE", headers=admin_headers).status_code == 404

    edit = {"base_url": "https://fake.example/", "pr_signature": "PR!", "anon_pr_signature": "APR", "anon": True,
            "personal_release": True, "source_tag": "FK", "type_ids": {"WEB-DL": 44}}
    assert client.put("/api/settings/trackers/FAKE", headers=admin_headers, json=edit).status_code == 200
    after = client.get("/api/settings/trackers/FAKE", headers=admin_headers).json()
    assert (after["pr_signature"], after["anon"], after["personal_release"], after["source_tag"]) == ("PR!", True, True, "FK")
    assert after["type_ids"] == {"WEB-DL": 44} and after["signature"] == "[center]seed[/center]"  # untouched
    assert after["api_key_set"] is True and after["base_url"] == "https://fake.example"

    # omitting fields keeps them; secrets are never wiped by an empty value
    client.put("/api/settings/trackers/FAKE", headers=admin_headers, json={"base_url": "https://fake.example", "api_key": ""})
    same = client.get("/api/settings/trackers/FAKE", headers=admin_headers).json()
    assert same["pr_signature"] == "PR!" and same["anon"] is True and same["api_key_set"] is True


def test_a_new_tracker_needs_its_secrets(client, admin_headers):
    r = client.put("/api/settings/trackers/NEW", headers=admin_headers, json={"base_url": "https://n.example"})
    assert r.status_code == 422


def test_import_endpoint_reports_ignored_and_applied(client, admin_headers):
    text = "config = " + repr(FULL)
    out = client.post("/api/settings/import", headers=admin_headers, json={"content": text}).json()
    assert "DISCORD" not in out["ignored"] and "screenshots" in out["applied"]
    assert out["settings"]["screenshot_width"] == 600 and out["settings"]["use_global_sigs"] is True
    assert out["settings"]["default_trackers"] == ["GOOD"]  # MISSING does not exist, so it is dropped


def _fake_torrent(tmp_path):
    from torf import Torrent
    content = tmp_path / "Rel"
    content.mkdir()
    (content / "a.bin").write_bytes(b"x" * 20000)
    t = Torrent(path=content, trackers=["https://t.example/announce"], private=True)
    t.generate()
    path = tmp_path / "x.torrent"
    t.write(path)
    return path, t.infohash


def _fake_client():
    client = MagicMock()
    client.__enter__.return_value = client
    client.torrents_add.return_value = SimpleNamespace(success_count=1, failure_count=0)
    return client


def test_qbit_without_limits_changes_nothing(tmp_path):
    torrent, _ = _fake_torrent(tmp_path)
    client = _fake_client()
    with patch("app.uploader.qbit.qbittorrentapi.Client", return_value=client):
        assert seed_torrent(QbitConfig(), torrent, tmp_path) == []
    client.torrents_set_share_limits.assert_not_called()


def test_qbit_applies_seeding_limits_to_the_added_torrent(tmp_path):
    torrent, info_hash = _fake_torrent(tmp_path)
    client = _fake_client()
    cfg = QbitConfig(seed_ratio_limit=2.0, seed_time_limit=1440, seed_action="pause")
    with patch("app.uploader.qbit.qbittorrentapi.Client", return_value=client):
        assert seed_torrent(cfg, torrent, tmp_path) == []
    kwargs = client.torrents_set_share_limits.call_args.kwargs
    assert kwargs == {"torrent_hashes": info_hash, "ratio_limit": 2.0, "seeding_time_limit": 1440, "share_limit_action": "Stop"}


def test_qbit_unset_limit_keeps_the_global_one(tmp_path):
    torrent, _ = _fake_torrent(tmp_path)
    client = _fake_client()
    with patch("app.uploader.qbit.qbittorrentapi.Client", return_value=client):
        seed_torrent(QbitConfig(seed_ratio_limit=1.5), torrent, tmp_path)
    kwargs = client.torrents_set_share_limits.call_args.kwargs
    assert kwargs["ratio_limit"] == 1.5 and kwargs["seeding_time_limit"] == -2 and "share_limit_action" not in kwargs


def test_qbit_limits_failure_only_warns(tmp_path):
    import qbittorrentapi
    torrent, _ = _fake_torrent(tmp_path)
    client = _fake_client()
    client.torrents_set_share_limits.side_effect = qbittorrentapi.APIConnectionError("down")
    with patch("app.uploader.qbit.qbittorrentapi.Client", return_value=client):
        warnings = seed_torrent(QbitConfig(seed_time_limit=60), torrent, tmp_path)
    assert len(warnings) == 1 and "límites de seeding" in warnings[0]


def test_qbit_old_server_without_per_torrent_action_still_gets_limits(tmp_path):
    torrent, _ = _fake_torrent(tmp_path)
    client = _fake_client()
    client.torrents_set_share_limits.side_effect = [TypeError("unexpected keyword"), None]
    with patch("app.uploader.qbit.qbittorrentapi.Client", return_value=client):
        warnings = seed_torrent(QbitConfig(seed_ratio_limit=1, seed_action="pause"), torrent, tmp_path)
    assert client.torrents_set_share_limits.call_count == 2 and len(warnings) == 1

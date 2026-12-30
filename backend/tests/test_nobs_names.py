"""Names written from a template, in the order the NOBS upload guide asks for. Titles are invented; the shapes are the guide's examples."""

import pytest

from app.uploader.models import AudioTrack, MediaKind, MediaMetadata, Release
from app.uploader.nametemplate import (
    NOBS_DISC_TEMPLATE,
    NOBS_GAME_TEMPLATE,
    NOBS_WEB_TEMPLATE,
    audio_block,
    language_code,
    render_name,
    unknown_name_placeholders,
)
from app.uploader.naming import apply_mediainfo, release_flags
from app.uploader.trackers.unit3d import Unit3dConfig, bad_file_names, payload_preview, screenshot_problems, tracker_name

NOBS_RULES = {
    "name_template": NOBS_WEB_TEMPLATE, "name_template_disc": NOBS_DISC_TEMPLATE, "name_template_game": NOBS_GAME_TEMPLATE,
    "min_screenshots": 4, "screenshot_width": 600, "screenshot_links": False, "require_direct_images": True, "forbidden_file_chars": True,
    "description_template": "{movie_trailer}\n\n{screenshots}",
}


def _t(language, codec, channels, obj="", **kw):
    return AudioTrack(language=language, codec=codec, channels=channels, obj=obj, **kw)


def _meta(**kw):
    base = dict(kind=MediaKind.MOVIE, title="Un amor", year=2023, resolution="1080p", release_type="WEB-DL", source="WEB-DL", video_codec="H.264",
                audio_tracks=[_t("es", "DD+", "2.0")])
    return MediaMetadata(**(base | kw))


def _cfg(**kw):
    return Unit3dConfig(name="NOBS", base_url="https://n.example", api_key="k", announce_url="https://n.example/a/pk", **kw)


def test_movie_web_dl_only_spanish():
    assert render_name(NOBS_WEB_TEMPLATE, _meta()) == "Un amor 2023 1080p WEB-DL ESP DD+ 2.0 H.264"


def test_episode_with_service_dual_and_group():
    meta = _meta(kind=MediaKind.TV, title="Rey de Tulsa", original_title="Rey de Tulsa", year=2022, season=4, episode=9, service="SKY",
                 audio_tracks=[_t("es", "DD+", "5.1"), _t("en", "DD+", "5.1")], release_group="SPWEB")
    assert render_name(NOBS_WEB_TEMPLATE, meta) == "Rey de Tulsa 2022 S04E09 1080p SKY WEB-DL DUAL DD+ 5.1 H.264-SPWEB"


def test_season_pack_webrip_uses_x265_and_no_group_dash():
    meta = _meta(kind=MediaKind.TV, title="Élite", year=2018, season=5, release_type="WEBRip", source="WEBRip", video_codec="HEVC",
                 audio_tracks=[_t("es", "AAC", "5.1")])
    assert render_name(NOBS_WEB_TEMPLATE, meta) == "Élite 2018 S05 1080p WEBRip ESP AAC 5.1 x265"


def test_encode_with_different_codecs_lists_each_language():
    meta = _meta(release_type="Encode", source="BluRay", video_codec="x264", title="Como Dios", year=2003, audio_tracks=[_t("en", "DD", "5.1"), _t("es", "DTS", "5.1")])
    assert render_name(NOBS_WEB_TEMPLATE, meta) == "Como Dios 2003 1080p BluRay ESP DTS 5.1 ING DD 5.1 x264"


def test_uhd_encode_with_dolby_vision_and_hdr_before_the_codec():
    meta = _meta(release_type="Encode", source="UHD BluRay", resolution="2160p", video_codec="AV1", hdr="DV HDR",
                 audio_tracks=[_t("es", "DTS", "5.1"), _t("en", "DD", "5.1")])
    assert render_name(NOBS_WEB_TEMPLATE, meta) == "Un amor 2023 2160p UHD BluRay ESP DTS 5.1 ING DD 5.1 DV HDR AV1"


def test_remux_with_aka_cut_and_atmos():
    meta = _meta(title="El anillo", original_title="The Ring", year=2001, montage="Extended", resolution="2160p", release_type="Remux", source="UHD BluRay",
                 video_codec="HEVC", hdr="DV HDR", audio_tracks=[_t("es", "TrueHD", "7.1", "Atmos"), _t("en", "TrueHD", "7.1", "Atmos")], release_group="FraMeSToR")
    assert render_name(NOBS_DISC_TEMPLATE, meta) == "El anillo AKA The Ring 2001 Extended 2160p UHD BluRay REMUX DV HDR HEVC DUAL TrueHD 7.1 Atmos-FraMeSToR"


def test_full_disc_has_region_and_disc_source_label():
    meta = _meta(title="Brujas", year=2024, release_type="Full Disc", source="BluRay", video_codec="AVC", region="USA",
                 audio_tracks=[_t("es", "TrueHD", "7.1", "Atmos"), _t("en", "TrueHD", "7.1", "Atmos")])
    assert render_name(NOBS_DISC_TEMPLATE, meta) == "Brujas 2024 1080p USA Blu-ray AVC DUAL TrueHD 7.1 Atmos"


def test_dvd_remux_has_no_resolution_nor_codec():
    meta = _meta(title="Ultravioleta", year=2006, resolution="480p", release_type="Remux", source="DVD", video_codec="MPEG-2",
                 audio_tracks=[_t("es", "DD", "5.1"), _t("en", "DD", "5.1")])
    assert render_name(NOBS_DISC_TEMPLATE, meta) == "Ultravioleta 2006 DVD REMUX DUAL DD 5.1"


def test_original_version_with_spanish_subtitles_is_vose_and_without_is_vo():
    meta = _meta(kind=MediaKind.TV, title="Doctor Quién", year=2018, season=11, episode=3, audio_tracks=[_t("en", "DD", "5.1")], subtitle_languages=["es", "en"])
    assert render_name(NOBS_WEB_TEMPLATE, meta) == "Doctor Quién 2018 S11E03 1080p WEB-DL VOSE ING DD 5.1 H.264"
    assert render_name(NOBS_WEB_TEMPLATE, meta.model_copy(update={"subtitle_languages": ["en"]})) == "Doctor Quién 2018 S11E03 1080p WEB-DL VO ING DD 5.1 H.264"


def test_latino_only_is_lat_and_never_replaces_castellano():
    assert audio_block(_meta(audio_tracks=[_t("es-419", "DD+", "5.1")])) == "LAT DD+ 5.1"
    assert audio_block(_meta(audio_tracks=[_t("es-419", "DD", "5.1"), _t("es", "DD", "5.1"), _t("en", "DD", "5.1")])) == "ESP DD 5.1 LAT DD 5.1 ING DD 5.1"


def test_commentary_tracks_and_second_tracks_of_a_language_are_left_out():
    meta = _meta(audio_tracks=[_t("es", "DD", "5.1"), _t("es", "AAC", "2.0"), _t("en", "DD", "5.1", title="Director commentary")])
    assert audio_block(meta) == "ESP DD 5.1"


def test_episode_ranges():
    assert render_name("{tvtag}", _meta(kind=MediaKind.TV, season=1, episode=5, episodes=[5, 6, 7, 8])) == "S01E05-08"
    assert render_name("{tvtag}", _meta(kind=MediaKind.TV, season=1, episode=5, episodes=[5, 6])) == "S01E05E06"


def test_hi10p_only_for_sdr_10_bit_avc():
    assert "Hi10P" in render_name(NOBS_WEB_TEMPLATE, _meta(release_type="Encode", source="BluRay", video_codec="x264", bit_depth=10))
    assert "Hi10P" not in render_name(NOBS_WEB_TEMPLATE, _meta(release_type="Encode", source="BluRay", video_codec="x265", bit_depth=10))


def test_a_game_template_leaves_no_empty_brackets():
    meta = MediaMetadata(kind=MediaKind.GAME, title="Hades", year=2020, platform_key="PS5")
    assert render_name(NOBS_GAME_TEMPLATE, meta) == "Hades (2020) [PS5]"
    assert render_name(NOBS_GAME_TEMPLATE, meta.model_copy(update={"platform_key": None, "year": None})) == "Hades"


@pytest.mark.parametrize("iso, code", [("es", "ESP"), ("es-419", "LAT"), ("en", "ING"), ("ja", "JAP"), ("sv", "SUE"), ("", "")])
def test_language_codes(iso, code):
    assert language_code(iso) == code


def test_a_tracker_can_write_a_language_its_own_way():
    assert language_code("es-419", {"es-419": "LATAM"}) == "LATAM"


def test_unknown_placeholders_are_reported_and_cannot_be_stored():
    assert unknown_name_placeholders("{title} {nope}") == ["nope"]
    with pytest.raises(ValueError):
        _cfg(name_template="{title} {nope}")


def test_the_nobs_rules_fit_a_tracker_config():
    cfg = _cfg(**NOBS_RULES)
    assert cfg.min_screenshots == 4 and cfg.screenshot_width == 600 and not cfg.screenshot_links


def test_release_flags_are_read_from_the_file_name():
    flags = release_flags("Show.2022.S04E09.1080p.SKY.WEB-DL.REPACK2.DS4K.Hybrid.IMAX.Directors.Cut.mkv")
    assert flags["service"] == "SKY" and flags["repack"] == "REPACK2" and flags["ds4k"] and flags["hybrid"] and flags["ratio"] == "IMAX"
    assert flags["montage"] == "Director's Cut"


def test_a_web_dl_with_an_encoder_signature_is_a_webrip_but_a_plain_x264_is_not():
    meta = _meta()
    assert apply_mediainfo(meta, {"writing_library": "x265 3.5"}).release_type == "WEBRip"
    assert apply_mediainfo(meta, {"writing_library": "x264 core 164 r3095"}).release_type == "WEB-DL"
    assert apply_mediainfo(meta, {"audio_tracks": [{"language": "es", "codec": "DD", "channels": "5.1"}], "hdr": "DV", "bit_depth": 10}).hdr == "DV"


def _release(meta, **kw):
    return Release(path="/media/x.mkv", name="Un.amor.2023.1080p.WEB-DL.H.264", meta=meta, **kw)


def test_the_tracker_gets_the_template_name_and_the_review_can_override_it():
    release = _release(_meta())
    assert tracker_name(_cfg(name_template=NOBS_WEB_TEMPLATE), release.name, release) == "Un amor 2023 1080p WEB-DL ESP DD+ 2.0 H.264"
    assert tracker_name(_cfg(), release.name, release) == release.name                       # no template: the plain name
    release.name_overrides["NOBS"] = "Mi nombre"
    assert tracker_name(_cfg(name_template=NOBS_WEB_TEMPLATE), release.name, release) == "Mi nombre"


def test_an_untagged_audio_track_is_reported_in_the_review():
    release = _release(_meta(audio_tracks=[_t("", "DD", "5.1")]), screenshot_urls=["https://i.ibb.co/a/1.png"] * 4)
    problems = payload_preview(_cfg(**NOBS_RULES), release, False)["problems"]
    assert any("no tiene idioma marcado" in p for p in problems)


def test_screenshots_must_be_direct_links_at_the_trackers_width():
    release = _release(_meta(), screenshot_urls=["https://ibb.co/YB4njnSZ", "https://i.ibb.co/x/crear3.jpg"])
    cfg = _cfg(require_direct_images=True, screenshot_width=600)
    assert any("enlace directo" in p and "ibb.co/YB4njnSZ" in p for p in screenshot_problems(cfg, release, ""))
    assert any("[img=350]" in p for p in screenshot_problems(cfg, release, "[center][img=350]https://i.ibb.co/x/crear3.jpg[/img][/center]"))
    assert screenshot_problems(cfg, _release(_meta(), screenshot_urls=["https://i.ibb.co/x/crear3.jpg"]), "[img=600]https://i.ibb.co/x/crear3.jpg[/img]") == []


def test_nobs_description_has_trailer_and_unlinked_600px_screenshots_and_no_synopsis():
    from app.uploader.trackers.unit3d import describe_for
    meta = _meta(overview="Sinopsis", trailer_url="https://www.youtube.com/watch?v=XV6ROKe9X6c")
    release = _release(meta, screenshot_urls=[f"https://i.ibb.co/a/{i}.png" for i in range(4)])
    text = describe_for(_cfg(**NOBS_RULES), release, False)
    assert text.startswith("[center][youtube]XV6ROKe9X6c[/youtube][/center]")
    assert text.count("[img=600]") == 4 and "[url=" not in text and "Sinopsis" not in text
    tv = release.model_copy(update={"meta": meta.model_copy(update={"kind": MediaKind.TV})})
    assert "[youtube]" not in describe_for(_cfg(**NOBS_RULES), tv, False)


def test_forbidden_file_names(tmp_path):
    (tmp_path / "Movie").mkdir()
    (tmp_path / "Movie" / "Ok - Name.mkv").write_text("x")
    (tmp_path / "Movie" / "NUL.mkv").write_text("x")
    assert bad_file_names(tmp_path / "Movie") == ["NUL.mkv"]


def test_the_general_template_reaches_trackers_without_their_own():
    from app.settings_store import AppSettings
    own = _cfg(name_template="{title}").model_copy(update={"name": "OWN"})
    out = _cfg(use_general_name=False).model_copy(update={"name": "OUT"})
    settings = AppSettings(name_template=NOBS_WEB_TEMPLATE, trackers=[_cfg(), own, out])
    assert settings.effective_tracker("NOBS").name_template == NOBS_WEB_TEMPLATE
    assert settings.effective_tracker("OWN").name_template == "{title}"
    assert settings.effective_tracker("OUT").name_template == ""
    assert settings.tracker("NOBS").name_template == ""                      # what the editor shows is what is stored


def test_a_dual_audio_template_with_the_languages_written_out():
    tracks = [AudioTrack(language=code, codec="DD+", channels="5.1", obj="Atmos") for code in ("es-ES", "es-419")]
    meta = MediaMetadata(kind=MediaKind.TV, title="Nocturne", year=2025, season=1, episode=9, resolution="1080p", source="WEB-DL",
                         release_type="WEB-DL", video_codec="H.264", audio_tracks=tracks)
    template = "{title} {movie_year} {tvtag} {resolution} {source} {type} {dual} {audio_spec} {hdr} {codec} {languages}"
    assert render_name(template, meta) == "Nocturne S01E09 1080p WEB-DL Dual-Audio DD+ 5.1 Atmos H.264 Latino-Castellano"


@pytest.mark.parametrize(("tracks", "block"), [
    ([("es", ""), ("es-419", "")], "ESP DD+ 5.1 LAT DD+ 5.1"),
    ([("es", "Latino"), ("en", "")], "LAT DD+ 5.1 ING DD+ 5.1"),
    ([("es", "Español (Latinoamérica)")], "LAT DD+ 5.1"),
    ([("es", "Castellano"), ("es", "Latino")], "ESP DD+ 5.1 LAT DD+ 5.1"),
    ([("es", "Flat mix"), ("en", "")], "DUAL DD+ 5.1"),
])
def test_latino_is_never_called_castilian_nor_dual(tracks, block):
    meta = _meta(audio_tracks=[_t(language, "DD+", "5.1", title=title) for language, title in tracks])
    assert audio_block(meta) == block


@pytest.mark.parametrize(("languages", "block"), [
    (["es-mx"], "LAT DD+ 5.1"),
    (["es", "es-mx"], "ESP DD+ 5.1 LAT DD+ 5.1"),
    (["es", "es-419"], "ESP DD+ 5.1 LATAM DD+ 5.1"),
])
def test_renaming_es_419_keeps_the_other_latino_codes_latino(languages, block):
    meta = _meta(audio_tracks=[_t(language, "DD+", "5.1") for language in languages])
    assert audio_block(meta, {"es-419": "LATAM"}) == block

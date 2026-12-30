from app.uploader.models import MediaKind, MediaMetadata
from app.uploader.naming import build_release_name, parse_filename


def test_parse_movie():
    meta = parse_filename("Some.Movie.2020.1080p.WEB-DL.H.264-GRP.mkv")
    assert meta.kind is MediaKind.MOVIE
    assert meta.title == "Some Movie"
    assert meta.year == 2020
    assert meta.resolution == "1080p"
    assert meta.source == "WEB-DL"
    assert meta.release_group == "GRP"


def test_parse_episode():
    meta = parse_filename("Some.Show.S02E05.720p.WEB-DL.H.264-GRP.mkv")
    assert meta.kind is MediaKind.TV
    assert (meta.season, meta.episode) == (2, 5)


def test_build_name_movie():
    meta = MediaMetadata(
        kind=MediaKind.MOVIE, title="Some Movie", year=2020, resolution="1080p",
        source="WEB-DL", video_codec="H.264", release_group="GRP",
    )
    assert build_release_name(meta) == "Some.Movie.2020.1080p.WEB-DL.H.264-GRP"


def test_build_name_strips_illegal_chars():
    meta = MediaMetadata(kind=MediaKind.MOVIE, title='A: B/C?', year=1999)
    assert build_release_name(meta) == "A.BC.1999"


def test_build_name_episode():
    meta = MediaMetadata(kind=MediaKind.TV, title="Show", season=1, episode=3, resolution="720p")
    assert build_release_name(meta) == "Show.S01E03.720p"

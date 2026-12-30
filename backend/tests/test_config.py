from pathlib import Path

from app.config import Settings


def test_uploads_default_to_data_dir(tmp_path):
    s = Settings(data_dir=tmp_path / "data")
    assert s.upload_root == tmp_path / "data" / "media"
    assert s.allowed_roots == [(tmp_path / "data" / "media").resolve()]


def test_upload_dir_overrides_and_becomes_the_allowed_root(tmp_path):
    media = tmp_path / "media" / "downloads"
    s = Settings(data_dir=tmp_path / "data", upload_dir=media)
    assert s.upload_root == media
    assert s.allowed_roots == [media.resolve()]


def test_explicit_media_roots_win_over_upload_dir(tmp_path):
    s = Settings(data_dir=tmp_path / "d", upload_dir=tmp_path / "dl", media_roots=[tmp_path / "m"])
    assert s.allowed_roots == [(tmp_path / "m").resolve()]
    assert s.upload_root == tmp_path / "dl"


def test_env_var_sets_upload_dir(monkeypatch, tmp_path):
    monkeypatch.setenv("AUR_UPLOAD_DIR", str(tmp_path / "x"))
    assert Settings().upload_root == Path(tmp_path / "x")

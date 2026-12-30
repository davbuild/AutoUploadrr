from pathlib import Path

import pytest

from app.uploader.games import analyze, clean_title, platform_from_serial


@pytest.mark.parametrize("raw,title", [
    ("Super Mario World (USA).sfc", "Super Mario World"),
    ("Legend of Zelda, The - A Link to the Past (Europe) (En,Fr,De) (Rev 1) [!].sfc", "The Legend of Zelda: A Link to the Past"),
    ("Mr. Driller (USA).zip", "Mr. Driller"),
    ("Jet Moto 2 (USA).chd", "Jet Moto 2"),
    ("Some.Game.Name.v1.02.nsp", "Some Game Name"),
    ("God of War Deluxe Edition CUSA12345 v1.05.pkg", "God of War"),
])
def test_clean_title(raw, title):
    assert clean_title(raw)[0] == title


def test_clean_title_extras():
    _, extras = clean_title("Sonic (USA) (1994) (v1.1).md")
    assert extras["region"] == "USA" and extras["year"] == "1994"


def test_serials():
    assert platform_from_serial("Game PPSA01234") == ("PS5", "PPSA01234")
    assert platform_from_serial("CUSA-12345")[0] == "PS4"
    assert platform_from_serial("BLUS30443")[0] == "PS3"
    assert platform_from_serial("Game [0100ABCDEF123000]")[0] == "SWITCH"
    assert platform_from_serial("Plain Title") is None


def test_file_detection():
    info = analyze(Path("/x/Super Mario World (USA).sfc"))
    assert info and info.platform == "SNES"
    assert analyze(Path("/x/README.md")) is None          # Markdown is not a Mega Drive ROM
    assert analyze(Path("/x/movie.mkv")) is None
    assert analyze(Path("/x/Game.sfc.part")) is None


def test_folder_detection():
    ps4 = analyze(Path("/x/Cool Game CUSA00001"), ["sce_sys/param.sfo", "eboot.bin"])
    assert ps4 and ps4.platform == "PS4"
    discs = analyze(Path("/x/FF7 PS1"), ["FF7 (Disc 1).cue", "FF7 (Disc 1).bin", "FF7 (Disc 2).cue", "FF7 (Disc 2).bin"])
    assert discs and discs.title == "FF7" and discs.platform == "PS1"
    assert analyze(Path("/x/Show.S01"), ["a.mkv", "b.mkv"]) is None
    assert analyze(Path("/x/docs"), ["a.txt"]) is None


def test_pack_hint():
    info = analyze(Path("/x/Nintendo NES romset collection"), ["a.nes", "b.nes"])
    assert info is None or info.is_pack


def test_zip_is_a_game_by_what_it_holds(tmp_path):
    import zipfile
    rom = tmp_path / "Mario & Luigi - Superstar Saga (Europe) (En,Fr,De,Es,It).zip"
    with zipfile.ZipFile(rom, "w") as z:
        z.writestr("Mario & Luigi - Superstar Saga (Europe) (En,Fr,De,Es,It).gba", b"x")
    info = analyze(rom)
    assert info and info.platform == "GBA" and info.title == "Mario & Luigi: Superstar Saga"
    docs = tmp_path / "docs.zip"
    with zipfile.ZipFile(docs, "w") as z:
        z.writestr("notes.txt", b"x")
    assert analyze(docs) is None
    show = tmp_path / "Show (USA).zip"
    with zipfile.ZipFile(show, "w") as z:
        z.writestr("a.mkv", b"x")
    assert analyze(show) is None
    assert analyze(tmp_path / "broken.zip") is None


@pytest.mark.parametrize("raw,found", [
    ("Game (USA) (Beta 2).zip", ["beta"]),
    ("Foo (Proto 1).nes", ["proto"]),
    ("Zelda (Japan) (Rev 1).sfc", ["rev"]),
    ("Mario (USA, Europe) (Switch Online).zip", ["switch_online"]),
    ("X (Virtual Console, Rev A).zip", ["virtual_console", "rev"]),
    ("Y (Auto Demo).zip", ["demo"]),
    ("W (Alt).gba", ["alt"]),
    ("Q (Sample).gb", ["sample"]),
    ("Beta Ball (USA).zip", []),          # a word of the title is not a variant
    ("Betamax (USA).zip", []),
    ("Z (USA).zip", []),
    ("A (USA) (Alpha).zip", ["alpha"]),
    ("B (USA) (Possible Proto).zip", ["proto"]),
    ("C (USA) (Pre-Release).zip", ["preview"]),
    ("D (USA) (Kiosk).zip", ["kiosk"]),
    ("E (Japan) (Taikenban).zip", ["trial"]),
    ("F (USA) (Debug).zip", ["test"]),
    ("G (USA) (Tech Demo).zip", ["demo"]),
    ("H (USA) (Review Copy).zip", ["test"]),
    ("Test Drive (USA).zip", []),
])
def test_variants(raw, found):
    from app.uploader.games import variants_of
    assert variants_of(raw) == found


def test_analyze_carries_variants():
    assert analyze(Path("Super Game (USA) (Proto 1).sfc")).variants == ["proto"]


async def _game_job(client, tmp_path, monkeypatch, filename):
    from app import jobs
    from app.uploader.models import MediaKind, MediaMetadata, Release
    from app.uploader.pipeline import UploadPipeline
    rom = tmp_path / filename
    rom.write_bytes(b"x")
    info = analyze(rom)
    meta = MediaMetadata(kind=MediaKind.GAME, title=info.title, platform_key="SNES", variants=info.variants)
    release = Release(path=rom, meta=meta, name="Super.Game.SNES")

    async def fake_prepare(self, content, pick=None):
        return release

    monkeypatch.setattr(UploadPipeline, "prepare", fake_prepare)
    job_id = jobs.new_job(created_by=1, source=str(rom), trackers=["T"], review=False)
    jobs.update_job(job_id, output_path=str(rom))
    await client.app.state.runner._prepare(job_id)
    return jobs.get_job(job_id)


async def test_a_beta_is_kept_out_of_the_trackers(client, admin_headers, tmp_path, monkeypatch):
    job = await _game_job(client, tmp_path, monkeypatch, "Super Game (USA) (Beta).sfc")
    assert job.status == "discarded" and job.release and "Beta" in " ".join(e.message for e in __import__("app.jobs", fromlist=["x"]).events_after(job.id))


async def test_a_plain_game_goes_on_and_the_choice_is_a_setting(client, admin_headers, tmp_path, monkeypatch):
    job = await _game_job(client, tmp_path, monkeypatch, "Super Game (USA).sfc")
    assert job.status != "discarded"
    resp = client.put("/api/settings/general", headers=admin_headers, json={"game_variants_skip": ["rev"]})
    assert resp.status_code == 200
    assert (await _game_job(client, tmp_path, monkeypatch, "Other (USA) (Beta).sfc")).status != "discarded"
    assert (await _game_job(client, tmp_path, monkeypatch, "Third (USA) (Rev 1).sfc")).status == "discarded"
    assert client.put("/api/settings/general", headers=admin_headers, json={"game_variants_skip": ["nope"]}).status_code == 422


def test_every_variant_is_kept_out_by_default():
    from app.settings_store import AppSettings
    from app.uploader.games import VARIANT_LABELS
    assert set(AppSettings().game_variants_skip) == set(VARIANT_LABELS)

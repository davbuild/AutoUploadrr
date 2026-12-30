from app.uploader.config_import import import_config

FAKE = {
    "DEFAULT": {
        "tmdb_api": "tmdb-fake",
        "img_host_1": "imgbox", "img_host_2": "imgbb", "img_host_3": "pixhos",
        "img_host_4": "ptscreens", "img_host_5": "lensdump", "img_host_6": "ptpimg",
        "imgbb_api": "IMGBB_API", "ptscreens_api": "real-ptscreens-key", "lensdump_api": "LENSDUMP_API",
        "ptpimg_api": "real-ptpimg-key",
    },
    "qbit": {"qbit_url": "http://10.0.0.5", "qbit_port": "8081", "qbit_user": "u", "qbit_pass": "p"},
    "TRACKERS": {
        "default_trackers": "GOOD, OTHER",
        "GOOD": {
            "announce_url": "https://good.example/announce/abc123",
            "api_key": "key-good",
            "signature": "[center]sig[/center]",
            "anon_signature": "[center]anon[/center]",
        },
        "PLACEHOLDER": {"announce_url": "https://p.example/announce/YOUR_PASSKEY", "api_key": "API_KEY"},
        "NOAPI": {"announce_url": "https://n.example/announce/abc", "username": "x", "password": "y"},
        "MANUAL": {},
    },
}


def test_imports_only_filled_unit3d_trackers():
    cfg = import_config(FAKE)
    assert [t.name for t in cfg.trackers] == ["GOOD"]
    good = cfg.trackers[0]
    assert good.base_url == "https://good.example"
    assert good.signature == "[center]sig[/center]" and good.anon_signature == "[center]anon[/center]"
    assert {k for k in cfg.skipped if not k.startswith("image host")} == {"PLACEHOLDER", "NOAPI", "MANUAL"}
    assert cfg.default_trackers == ["GOOD", "OTHER"]


def test_placeholder_keys_ignored_and_qbit_parsed():
    cfg = import_config(FAKE)
    assert cfg.tmdb_api_key == "tmdb-fake"
    assert cfg.qbit and cfg.qbit.host == "http://10.0.0.5" and cfg.qbit.port == 8081


def test_image_hosts_keep_order_and_skip_unusable():
    cfg = import_config(FAKE)
    # imgbb/lensdump have placeholder keys; imgbox and pixhost need no key
    assert [(h.kind, h.api_key) for h in cfg.image_hosts] == [
        ("imgbox", ""), ("pixhost", ""), ("ptscreens", "real-ptscreens-key"), ("ptpimg", "real-ptpimg-key"),
    ]
    assert cfg.skipped["image host imgbb"] == "no real API key"
    assert cfg.skipped["image host lensdump"] == "no real API key"

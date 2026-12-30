from app.pathmaps import PathMap, translate


def test_paths_are_translated_by_whole_components_and_first_match_wins():
    maps = [PathMap(source="/tv", target="/media/tv"), PathMap(source="/tv", target="/other")]
    assert translate("/tv/Show/a.mkv", maps) == "/media/tv/Show/a.mkv"
    assert translate("/tv", maps) == "/media/tv"
    assert translate("/tvshows/a.mkv", maps) == "/tvshows/a.mkv"               # /tv is not a prefix of /tvshows
    assert translate("/movies/a.mkv", maps) == "/movies/a.mkv"
    assert translate("D:\\tv\\a.mkv", [PathMap(source="D:\\tv\\", target="/media/tv")]) == "/media/tv\\a.mkv"


def test_the_path_maps_setting_is_saved_and_validated(client, admin_headers):
    saved = client.put("/api/settings/general", headers=admin_headers, json={"hook_path_maps": [{"source": "/tv", "target": "/media/tv"}]})
    assert saved.status_code == 200 and saved.json()["hook_path_maps"] == [{"source": "/tv", "target": "/media/tv"}]
    for bad in ([{"source": "", "target": "/x"}], [{"source": "/a"}], [{"source": "/a", "target": "/b"}] * 21):
        assert client.put("/api/settings/general", headers=admin_headers, json={"hook_path_maps": bad}).status_code == 422
    assert client.put("/api/settings/general", headers=admin_headers, json={"hook_path_maps": []}).json()["hook_path_maps"] == []


def test_the_webhook_is_gone(client, admin_headers):
    assert client.post("/api/jobs/hook", headers=admin_headers, json={"eventType": "Test"}).status_code in (404, 405, 422)

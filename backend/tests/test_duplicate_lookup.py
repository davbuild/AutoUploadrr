import httpx
import respx

CONFIG = "config = {'TRACKERS': {'EMU': {'announce_url': 'https://emu.example/a/PASSKEY', 'api_key': 'tracker-secret'}, 'NOBS': {'announce_url': 'https://nobs.example/a/PASSKEY2', 'api_key': 'nobs-secret'}}}"
FILTER = "https://emu.example/api/torrents/filter"
NOBS = "https://nobs.example/api/torrents/filter"


def _item(name, **extra):
    attrs = {"name": name, "size": 4_000_000_000, "resolution": "1080p", "type": "WEB-DL", "season_number": None, "episode_number": None,
             "seeders": 12, "details_link": f"https://emu.example/torrents/{abs(hash(name)) % 1000}"}
    attrs.update(extra)
    return {"attributes": attrs}


def _setup(client, headers):
    client.post("/api/settings/import", headers=headers, json={"content": CONFIG})


def _lookup(client, headers, **body):
    return client.post("/api/duplicates/lookup", headers=headers, json={"tmdb_id": 10378, "kind": "movie", "trackers": ["EMU"], **body})


@respx.mock
def test_what_each_tracker_already_has_for_a_title(client, admin_headers):
    _setup(client, admin_headers)
    emu = respx.get(FILTER).mock(return_value=httpx.Response(200, json={"data": [_item("Big.Buck.Bunny.2008.1080p.WEB-DL-GRP"), _item("Big.Buck.Bunny.2008.2160p", resolution="2160p")]}))
    respx.get(NOBS).mock(return_value=httpx.Response(200, json={"data": []}))
    out = _lookup(client, admin_headers, trackers=["EMU", "NOBS"])
    assert out.status_code == 200
    by_tracker = {r["tracker"]: r for r in out.json()}
    assert by_tracker["EMU"]["total"] == 2 and by_tracker["EMU"]["error"] is None
    assert by_tracker["EMU"]["items"][0] == {"name": "Big.Buck.Bunny.2008.1080p.WEB-DL-GRP", "size": 4_000_000_000, "resolution": "1080p", "type": "WEB-DL",
                                             "season": None, "episode": None, "seeders": 12, "link": by_tracker["EMU"]["items"][0]["link"]}
    assert by_tracker["NOBS"] == {"tracker": "NOBS", "items": [], "total": 0, "error": None}
    request = emu.calls.last.request
    assert request.url.params["tmdbId"] == "10378" and "seasonNumber" not in request.url.params
    assert request.headers["authorization"] == "Bearer tracker-secret"


@respx.mock
def test_a_season_is_only_sent_for_series(client, admin_headers):
    _setup(client, admin_headers)
    route = respx.get(FILTER).mock(return_value=httpx.Response(200, json={"data": []}))
    _lookup(client, admin_headers, kind="tv", season=2)
    assert route.calls.last.request.url.params["seasonNumber"] == "2"
    _lookup(client, admin_headers, kind="movie", season=2)
    assert "seasonNumber" not in route.calls.last.request.url.params


@respx.mock
def test_a_long_list_is_cut_but_counted(client, admin_headers):
    _setup(client, admin_headers)
    respx.get(FILTER).mock(return_value=httpx.Response(200, json={"data": [_item(f"Release {i}") for i in range(50)]}))
    row = _lookup(client, admin_headers).json()[0]
    assert row["total"] == 50 and len(row["items"]) == 30


@respx.mock
def test_one_tracker_failing_does_not_hide_the_others(client, admin_headers):
    _setup(client, admin_headers)
    respx.get(FILTER).mock(return_value=httpx.Response(401, json={"message": "Unauthenticated"}))
    respx.get(NOBS).mock(side_effect=httpx.ConnectError("could not connect to https://nobs.example/?key=nobs-secret"))
    out = {r["tracker"]: r for r in _lookup(client, admin_headers, trackers=["EMU", "NOBS"]).json()}
    assert out["EMU"]["error"] == "La API key fue rechazada" and out["EMU"]["items"] == []
    assert out["NOBS"]["error"] == "El tracker no responde (ConnectError)"
    assert "nobs-secret" not in str(out) and "tracker-secret" not in str(out)


@respx.mock
def test_a_server_error_is_reported_with_its_code(client, admin_headers):
    _setup(client, admin_headers)
    respx.get(FILTER).mock(return_value=httpx.Response(503, text="down"))
    assert _lookup(client, admin_headers).json()[0]["error"] == "El tracker respondió HTTP 503"


def test_validation_and_access(client, admin_headers):
    _setup(client, admin_headers)
    assert _lookup(client, admin_headers, trackers=["NOPE"]).status_code == 422
    for bad in ({"tmdb_id": 0}, {"tmdb_id": "x"}, {"kind": "game"}, {"trackers": []}, {"season": -1}):
        assert _lookup(client, admin_headers, **bad).status_code == 422, bad
    assert client.post("/api/duplicates/lookup", json={"tmdb_id": 1, "trackers": ["EMU"]}).status_code == 401
    token = client.post("/api/tokens", headers=admin_headers, json={"name": "x"}).json()["token"]
    assert client.post("/api/duplicates/lookup", headers={"Authorization": f"Bearer {token}"}, json={"tmdb_id": 1, "trackers": ["EMU"]}).status_code == 403


@respx.mock
def test_repeated_trackers_are_asked_once(client, admin_headers):
    _setup(client, admin_headers)
    route = respx.get(FILTER).mock(return_value=httpx.Response(200, json={"data": []}))
    assert len(_lookup(client, admin_headers, trackers=["EMU", "EMU"]).json()) == 1 and route.call_count == 1

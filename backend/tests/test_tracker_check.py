import httpx
import pytest
import respx

from app.uploader.trackers.unit3d import Unit3dConfig, Unit3dTracker, _same_name

FILTER = "https://t.example/api/torrents/filter"
STOCK_TYPES = {1: "Full Disc", 2: "Remux", 3: "Encode", 4: "WEB-DL", 5: "WEBRip", 6: "HDTV"}
STOCK_RES = {1: "4320p", 2: "2160p", 3: "1080p", 4: "1080i", 5: "720p", 6: "576p", 7: "576i", 8: "480p", 9: "480i"}
STOCK_CATS = {1: "Movie", 2: "TV"}


def _cfg(**kw) -> Unit3dConfig:
    return Unit3dConfig(name="T", base_url="https://t.example", api_key="secret-api-key", announce_url="https://t.example/a/p", **kw)


def _server(types=STOCK_TYPES, resolutions=STOCK_RES, categories=STOCK_CATS):
    """A fake UNIT3D /filter endpoint: answers with one torrent whose type, resolution or category is the id's real name."""
    def handler(request: httpx.Request) -> httpx.Response:
        params = request.url.params
        for param, table, attribute in (("types[]", types, "type"), ("resolutions[]", resolutions, "resolution"),
                                        ("categories[]", categories, "category")):
            if param in params:
                name = table.get(int(params[param]))
                return httpx.Response(200, json={"data": [{"attributes": {attribute: name}}] if name else []})
        return httpx.Response(200, json={"data": []})   # the plain "does the key work" request
    return handler


async def _check(cfg=None):
    tracker = Unit3dTracker(cfg or _cfg())
    try:
        return await tracker.check_connection()
    finally:
        await tracker.aclose()


def _rows(result, group):
    return {row["key"]: row for row in result["ids"][group]}


# ---- the happy path and the id comparison --------------------------------------------------------------

@respx.mock
async def test_everything_matches():
    route = respx.get(FILTER).mock(side_effect=_server())
    result = await _check()
    assert result["ok"] and result["reachable"] and result["authenticated"] is True
    assert result["message"] == "Conexión correcta y todos los ids coinciden."
    assert isinstance(result["latency_ms"], int)
    statuses = {row["status"] for group in result["ids"].values() for row in group}
    assert statuses == {"ok"}
    assert route.call_count == 1 + 2 + 6 + 9                       # the key check plus one query per id
    assert route.calls.last.request.headers["authorization"] == "Bearer secret-api-key"
    assert "secret-api-key" not in str(result)


@respx.mock
async def test_an_id_that_means_something_else_on_this_tracker_is_reported():
    # this site numbers Remux 7 and uses id 2 for something else
    respx.get(FILTER).mock(side_effect=_server(types={**STOCK_TYPES, 2: "Encode", 3: "Remux"}))
    result = await _check()
    assert not result["ok"] and "no coinciden" in result["message"]
    rows = _rows(result, "type")
    assert rows["Remux"] == {"key": "Remux", "id": 2, "status": "mismatch", "found": "Encode"}
    assert rows["Encode"]["status"] == "mismatch" and rows["Encode"]["found"] == "Remux"
    assert rows["WEB-DL"]["status"] == "ok"


@respx.mock
async def test_ids_nobody_uploaded_under_are_unknown_not_wrong():
    respx.get(FILTER).mock(side_effect=_server(types={k: v for k, v in STOCK_TYPES.items() if k != 1}))   # no Full Disc yet
    result = await _check()
    assert result["ok"] is True and "no se pudieron confirmar" in result["message"]
    assert _rows(result, "type")["Full Disc"] == {"key": "Full Disc", "id": 1, "status": "unknown", "found": None}


@respx.mock
async def test_names_are_compared_ignoring_case_punctuation_and_plurals():
    respx.get(FILTER).mock(side_effect=_server(types={**STOCK_TYPES, 4: "WEBDL"}, resolutions={**STOCK_RES, 3: "1080P"},
                                               categories={1: "Movies", 2: "TV Shows"}))
    result = await _check()
    assert _rows(result, "type")["WEB-DL"]["status"] == "ok" and _rows(result, "resolution")["1080p"]["status"] == "ok"
    assert _rows(result, "category")["movie"]["status"] == "ok"
    assert _rows(result, "category")["tv"]["status"] == "mismatch"      # "TV Shows" is not "TV": shown, the user decides


@pytest.mark.parametrize(
    "found, ours, same",
    [("WEB-DL", "WEB-DL", True), ("webdl", "WEB-DL", True), ("Movies", "movie", True), ("1080P", "1080p", True),
     ("Remux", "Encode", False), ("", "x", False), ("TV", "Movie", False)],
)
def test_the_name_comparison(found, ours, same):
    assert _same_name(found, ours) is same


@respx.mock
async def test_an_id_query_that_fails_does_not_break_the_rest():
    def flaky(request):
        if request.url.params.get("types[]") == "3":
            return httpx.Response(500, text="boom")
        if request.url.params.get("types[]") == "4":
            return httpx.Response(200, text="<html>not json</html>")
        return _server()(request)

    respx.get(FILTER).mock(side_effect=flaky)
    result = await _check()
    assert _rows(result, "type")["Encode"]["status"] == "unknown" and _rows(result, "type")["WEB-DL"]["status"] == "unknown"
    assert _rows(result, "type")["HDTV"]["status"] == "ok" and result["authenticated"] is True


@respx.mock
async def test_a_huge_custom_table_is_capped():
    route = respx.get(FILTER).mock(side_effect=_server())
    await _check(_cfg(type_ids={f"Type {i}": i for i in range(100)}))
    assert route.call_count <= 1 + 40


# ---- when it cannot even get that far ----------------------------------------------------------------------------

@pytest.mark.parametrize("status", [401, 403])
@respx.mock
async def test_a_rejected_key_stops_there(status):
    route = respx.get(FILTER).mock(return_value=httpx.Response(status, json={"message": "Unauthenticated."}))
    result = await _check()
    assert result["authenticated"] is False and result["reachable"] is True and not result["ok"]
    assert "API key" in result["message"] and result["ids"] is None
    assert route.call_count == 1                                   # no id queries with a key that does not work


@respx.mock
async def test_a_url_that_is_not_unit3d_is_explained():
    respx.get(FILTER).mock(return_value=httpx.Response(404, text="Not found"))
    result = await _check()
    assert result["authenticated"] is None and "UNIT3D" in result["message"] and "404" in result["message"]


@respx.mock
async def test_an_html_page_instead_of_json_points_at_the_address_or_a_firewall():
    respx.get(FILTER).mock(return_value=httpx.Response(200, text="<html>Just a moment...</html>", headers={"content-type": "text/html"}))
    result = await _check()
    assert "no es JSON" in result["message"] and result["ids"] is None and not result["ok"]


@pytest.mark.parametrize("error", [httpx.ConnectError("could not connect to https://t.example/api?key=secret-api-key"),
                                   httpx.ReadTimeout("timed out")])
@respx.mock
async def test_an_unreachable_tracker_is_reported_without_repeating_the_error_text(error):
    respx.get(FILTER).mock(side_effect=error)
    result = await _check()
    assert result["reachable"] is False and result["authenticated"] is None and not result["ok"]
    assert type(error).__name__ in result["message"]
    assert "secret-api-key" not in str(result) and "t.example" not in result["message"]


# ---- endpoint ----------------------------------------------------------------------------------------------------

def _make_tracker(client, headers):
    body = {"base_url": "https://t.example", "api_key": "secret-api-key", "announce_url": "https://t.example/announce/pk"}
    assert client.put("/api/settings/trackers/T", headers=headers, json=body).status_code == 200


@respx.mock
def test_the_endpoint_runs_the_check_for_a_saved_tracker(client, admin_headers):
    _make_tracker(client, admin_headers)
    respx.get(FILTER).mock(side_effect=_server(types={**STOCK_TYPES, 2: "Encode"}))
    out = client.post("/api/settings/trackers/T/check", headers=admin_headers)
    assert out.status_code == 200
    body = out.json()
    assert body["authenticated"] is True and body["ok"] is False
    assert any(r["status"] == "mismatch" for r in body["ids"]["type"])
    assert "secret-api-key" not in out.text


def test_the_endpoint_needs_admin_and_a_known_tracker(client, admin_headers):
    _make_tracker(client, admin_headers)
    assert client.post("/api/settings/trackers/NOPE/check", headers=admin_headers).status_code == 404
    assert client.post("/api/settings/trackers/T/check").status_code == 401
    client.post("/api/users", headers=admin_headers, json={"email": "u@example.com", "password": "a-long-password-1"})
    token = client.post("/api/auth/login", json={"email": "u@example.com", "password": "a-long-password-1"}).json()["token"]
    assert client.post("/api/settings/trackers/T/check", headers={"Authorization": f"Bearer {token}"}).status_code == 403

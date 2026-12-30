from datetime import UTC, date, datetime

import httpx
import respx

from app.uploader import justwatch
from app.uploader.justwatch import JustWatchClient, JustWatchError

PACKAGES = {"data": {"packages": [
    {"packageId": 8, "clearName": "Netflix", "shortName": "nfx", "icon": "/icon/1/s100/netflix.{format}", "monetizationTypes": ["FLATRATE"]},
    {"packageId": 1899, "clearName": "HBO Max", "shortName": "mxx", "icon": "/icon/2/s100/max.{format}", "monetizationTypes": ["FLATRATE"]}]}}


def _movie(title, tmdb="8871"):
    return {"node": {"__typename": "Movie", "content": {"title": title, "fullPath": "/es/pelicula/x", "originalReleaseYear": 2000, "posterUrl": "/poster/1/s332/x.jpg", "externalIds": {"tmdbId": tmdb}},
                     "offers": [{"monetizationType": "RENT"}, {"monetizationType": "FREE"}]}}


def _season(show, season="Temporada 3", tmdb="270462"):
    return {"node": {"__typename": "Season", "content": {"title": season},
                     "show": {"content": {"title": show, "fullPath": "/es/serie/s", "originalReleaseYear": 2024, "posterUrl": "/poster/2/s332/s.jpg", "externalIds": {"tmdbId": tmdb}}}}}


def _fresh():
    justwatch._PACKAGE_CACHE.clear()
    justwatch._NEW_CACHE.clear()


def _answer(request: httpx.Request) -> httpx.Response:
    body = request.read().decode()
    if "packages(" in body:
        return httpx.Response(200, json=PACKAGES)
    return httpx.Response(200, json={"data": {"newTitles": {"edges": [_movie("El Grinch"), _season("La Revuelta"), _season("La Revuelta", "Temporada 2"), _movie("Sin id", "")]}}})


@respx.mock
async def test_a_platform_lists_its_titles_with_seasons_as_their_series_and_without_duplicates_or_unknown_ids():
    _fresh()
    respx.post(justwatch.API).mock(side_effect=_answer)
    client = JustWatchClient()
    found = await client.new_titles("es", "nfx", date(2026, 11, 10))
    await client.aclose()
    assert [(t["kind"], t["id"], t["title"], t["season"]) for t in found] == [("movie", 8871, "El Grinch", ""), ("tv", 270462, "La Revuelta", "Temporada 3")]
    assert [t["offer"] for t in found] == ["free", None]                  # the offer a person would pick first; none listed = unknown
    assert found[0]["poster_url"] == "https://images.justwatch.com/poster/1/s332/x.jpg" and found[0]["justwatch_url"] == "https://www.justwatch.com/es/pelicula/x"


@respx.mock
async def test_the_feed_groups_by_day_and_platform_and_leaves_empty_ones_out():
    _fresh()

    def answer(request):
        body = request.read().decode()
        if "packages(" in body:
            return httpx.Response(200, json=PACKAGES)
        today = datetime.now(UTC).date().isoformat()
        has = '"nfx"' in body and today in body                      # only Netflix, only today
        return httpx.Response(200, json={"data": {"newTitles": {"edges": [_movie("El Grinch")] if has else []}}})

    respx.post(justwatch.API).mock(side_effect=answer)
    client = JustWatchClient()
    feed = await client.feed("ES", ["nfx", "mxx"], days=2)
    await client.aclose()
    assert len(feed) == 1 and feed[0]["date"] == datetime.now(UTC).date().isoformat()
    assert [g["platform"]["name"] for g in feed[0]["groups"]] == ["Netflix"] and feed[0]["groups"][0]["titles"][0]["title"] == "El Grinch"
    assert feed[0]["groups"][0]["platform"]["logo_url"] is None or feed[0]["groups"][0]["platform"]["logo_url"].startswith("https://images.justwatch.com/")


@respx.mock
async def test_an_unreachable_or_changed_api_is_a_clear_error():
    _fresh()
    respx.post(justwatch.API).mock(return_value=httpx.Response(200, json={"errors": [{"message": "x"}], "data": None}))
    client = JustWatchClient()
    try:
        await client.feed("ES", ["nfx"], days=1)
        raise AssertionError("should have failed")
    except JustWatchError as exc:
        assert "API" in str(exc)
    finally:
        await client.aclose()


@respx.mock
def test_the_routes_need_a_session_and_answer(client, admin_headers):
    _fresh()
    respx.post(justwatch.API).mock(side_effect=_answer)
    assert client.get("/api/justwatch/new").status_code == 401
    packages = client.get("/api/justwatch/packages", headers=admin_headers, params={"country": "es"}).json()
    assert [p["name"] for p in packages] == ["Netflix", "HBO Max"] and packages[0]["logo_url"].endswith("netflix.webp")
    feed = client.get("/api/justwatch/new", headers=admin_headers, params={"country": "es", "platform": "nfx", "days": 1}).json()
    assert feed[0]["groups"][0]["titles"][0]["id"] == 8871
    assert client.get("/api/justwatch/new", headers=admin_headers, params={"platform": "NF X!"}).status_code == 422
    assert client.get("/api/justwatch/new", headers=admin_headers, params={"days": 30}).status_code == 422

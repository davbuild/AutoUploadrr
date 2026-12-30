import httpx
import respx

from app.uploader.models import MediaKind
from app.uploader.platforms import search_url, shape
from app.uploader.tmdb import TmdbClient
from tests.test_tmdb_search import KEY, _configure_tmdb

ES = {
    "link": "https://www.themoviedb.org/movie/603/watch?locale=ES",
    "flatrate": [{"provider_id": 8, "provider_name": "Netflix", "logo_path": "/n.jpg"}, {"provider_id": 149, "provider_name": "Movistar Plus+", "logo_path": None}],
    "rent": [{"provider_id": 2, "provider_name": "Apple TV", "logo_path": "/a.jpg"}],
    "buy": [{"provider_id": 3, "provider_name": "Google Play Movies", "logo_path": "/g.jpg"}],
}


def test_known_platforms_get_a_search_link_for_the_title_and_unknown_ones_do_not():
    assert search_url("Netflix", "The Matrix") == "https://www.netflix.com/search?q=The%20Matrix"
    assert search_url("Amazon Prime Video", "Up & Away") == "https://www.primevideo.com/search?phrase=Up%20%26%20Away"
    assert search_url("Apple TV Plus", "x") == "https://tv.apple.com/search?term=x" and search_url("Max", "x").startswith("https://play.max.com/")
    assert search_url("Google Play Movies", "x").startswith("https://play.google.com/") and search_url("Movistar Plus+", "x") is None
    assert search_url("Netflix basic with Ads", "x") is not None and search_url("Maxwell Streaming", "x") is None      # whole words only


def test_shape_orders_groups_keeps_logos_and_flags_availability():
    out = shape(ES, "ES", "The Matrix")
    assert out["country"] == "ES" and out["link"].endswith("locale=ES") and out["available"] is True
    assert list(out["groups"]) == ["flatrate", "rent", "buy"]                        # included in a subscription first; empty groups left out
    netflix = out["groups"]["flatrate"][0]
    assert netflix == {"id": 8, "name": "Netflix", "logo_url": "https://image.tmdb.org/t/p/w92/n.jpg", "search_url": "https://www.netflix.com/search?q=The%20Matrix"}
    assert out["groups"]["flatrate"][1]["logo_url"] is None and out["groups"]["flatrate"][1]["search_url"] is None
    nothing = shape({}, "FR", "x")
    assert nothing == {"country": "FR", "link": None, "groups": {}, "available": False}


@respx.mock
async def test_client_reads_one_country_of_the_answer():
    route = respx.get("https://api.themoviedb.org/3/movie/603/watch/providers").mock(
        return_value=httpx.Response(200, json={"id": 603, "results": {"ES": ES, "US": {"link": "https://x", "flatrate": []}}}))
    out = await TmdbClient(KEY).watch_providers(MediaKind.MOVIE, 603, "ES", "The Matrix")
    assert out["available"] and out["groups"]["flatrate"][0]["name"] == "Netflix" and route.called
    other = await TmdbClient(KEY).watch_providers(MediaKind.MOVIE, 603, "JP", "The Matrix")
    assert other["available"] is False and other["link"] is None


@respx.mock
async def test_series_use_the_tv_endpoint():
    respx.get("https://api.themoviedb.org/3/tv/1396/watch/providers").mock(return_value=httpx.Response(200, json={"results": {"ES": ES}}))
    assert (await TmdbClient(KEY).watch_providers(MediaKind.TV, 1396, "ES", "Breaking Bad"))["available"]


@respx.mock
def test_endpoint_returns_the_platforms_and_validates_its_input(client, admin_headers):
    assert client.get("/api/tmdb/watch?id=603").status_code == 401
    assert client.get("/api/tmdb/watch?id=603", headers=admin_headers).status_code == 409                    # no TMDb key yet
    _configure_tmdb(client, admin_headers)
    respx.get("https://api.themoviedb.org/3/movie/603/watch/providers").mock(return_value=httpx.Response(200, json={"results": {"ES": ES}}))
    respx.get("https://api.themoviedb.org/3/movie/603").mock(return_value=httpx.Response(200, json={"poster_path": "/m.jpg"}))
    out = client.get("/api/tmdb/watch", headers=admin_headers, params={"id": 603, "country": "es", "title": "The Matrix"})
    assert out.status_code == 200 and out.json()["country"] == "ES" and out.json()["groups"]["rent"][0]["name"] == "Apple TV"
    assert out.json()["poster_url"] == "https://image.tmdb.org/t/p/w92/m.jpg"
    for bad in ({"id": 0}, {"id": 603, "country": "ESP"}, {"id": 603, "country": "1"}, {"id": 603, "kind": "game"}):
        assert client.get("/api/tmdb/watch", headers=admin_headers, params=bad).status_code == 422


@respx.mock
def test_endpoint_reports_unknown_titles_and_tmdb_failures(client, admin_headers):
    _configure_tmdb(client, admin_headers)
    respx.get("https://api.themoviedb.org/3/movie/1/watch/providers").mock(return_value=httpx.Response(404))
    respx.get("https://api.themoviedb.org/3/movie/1").mock(return_value=httpx.Response(404))
    assert client.get("/api/tmdb/watch?id=1", headers=admin_headers).status_code == 404
    respx.get("https://api.themoviedb.org/3/movie/2/watch/providers").mock(return_value=httpx.Response(500))
    assert client.get("/api/tmdb/watch?id=2", headers=admin_headers).status_code == 502


NETFLIX_ONLY = {"link": "https://x", "flatrate": [{"provider_id": 8, "provider_name": "Netflix", "logo_path": None}]}
MOVISTAR_ONLY = {"link": "https://x", "flatrate": [{"provider_id": 149, "provider_name": "Movistar Plus+", "logo_path": None}]}


@respx.mock
async def test_the_platforms_of_a_country_are_merged_from_movies_and_series_most_popular_first():
    respx.get("https://api.themoviedb.org/3/watch/providers/movie").mock(return_value=httpx.Response(200, json={"results": [
        {"provider_id": 119, "provider_name": "Amazon Prime Video", "logo_path": "/p.jpg", "display_priorities": {"IT": 3}},
        {"provider_id": 8, "provider_name": "Netflix", "logo_path": "/n.jpg", "display_priorities": {"IT": 1}}]}))
    respx.get("https://api.themoviedb.org/3/watch/providers/tv").mock(return_value=httpx.Response(200, json={"results": [
        {"provider_id": 8, "provider_name": "Netflix", "logo_path": "/n.jpg", "display_priorities": {"IT": 1}},
        {"provider_id": 337, "provider_name": "Disney Plus", "logo_path": None, "display_priorities": {"IT": 2}}]}))
    out = await TmdbClient(KEY).providers("IT")
    assert [p["name"] for p in out] == ["Netflix", "Disney Plus", "Amazon Prime Video"]
    assert out[0] == {"id": 8, "name": "Netflix", "logo_url": "https://image.tmdb.org/t/p/w92/n.jpg"}


@respx.mock
async def test_a_search_can_be_limited_to_one_platform():
    respx.get("https://api.themoviedb.org/3/search/movie").mock(return_value=httpx.Response(200, json={"results": [
        {"id": 1, "title": "On Netflix", "release_date": "2020-01-01", "popularity": 5}, {"id": 2, "title": "On Movistar", "release_date": "2021-01-01", "popularity": 4}]}))
    respx.get("https://api.themoviedb.org/3/movie/1/watch/providers").mock(return_value=httpx.Response(200, json={"results": {"ES": NETFLIX_ONLY}}))
    respx.get("https://api.themoviedb.org/3/movie/2/watch/providers").mock(return_value=httpx.Response(200, json={"results": {"ES": MOVISTAR_ONLY}}))
    client = TmdbClient(KEY)
    hits = await client.search("x", MediaKind.MOVIE)
    only = await client.with_platforms(hits, "ES", only_available=True, limit=10, provider_ids=[149])
    assert [h["title"] for h in only] == ["On Movistar"] and "_ids" not in only[0]
    assert only[0]["platform_icons"] == [{"id": 149, "name": "Movistar Plus+", "logo_url": None}]
    assert len(await client.with_platforms(hits, "ES", only_available=True, limit=10)) == 2
    both = await client.with_platforms(hits, "ES", only_available=True, limit=10, provider_ids=[8, 149])
    assert [h["title"] for h in both] == ["On Netflix", "On Movistar"]                                      # a title of any of the chosen platforms stays


@respx.mock
async def test_what_is_popular_on_a_platform():
    route = respx.get("https://api.themoviedb.org/3/discover/movie").mock(return_value=httpx.Response(200, json={"results": [
        {"id": 7, "title": "Hit", "release_date": "2022-05-05", "popularity": 90, "poster_path": "/h.jpg"}]}))
    out = await TmdbClient(KEY).discover(MediaKind.MOVIE, [8, 119], "ES")
    assert out[0]["title"] == "Hit" and "_popularity" not in out[0]
    assert route.calls[0].request.url.params["with_watch_providers"] == "8|119" and route.calls[0].request.url.params["watch_region"] == "ES"


@respx.mock
def test_endpoints_for_the_platform_filter(client, admin_headers):
    assert client.get("/api/tmdb/providers?country=ES").status_code == 401
    _configure_tmdb(client, admin_headers)
    respx.get("https://api.themoviedb.org/3/watch/providers/movie").mock(return_value=httpx.Response(200, json={"results": [
        {"provider_id": 8, "provider_name": "Netflix", "logo_path": None, "display_priorities": {"NL": 1}}]}))
    respx.get("https://api.themoviedb.org/3/watch/providers/tv").mock(return_value=httpx.Response(200, json={"results": []}))
    out = client.get("/api/tmdb/providers", headers=admin_headers, params={"country": "nl"})
    assert out.status_code == 200 and out.json()[0]["name"] == "Netflix"
    assert client.get("/api/tmdb/providers", headers=admin_headers, params={"country": "NLD"}).status_code == 422
    respx.get("https://api.themoviedb.org/3/discover/tv").mock(return_value=httpx.Response(200, json={"results": [{"id": 5, "name": "Show", "first_air_date": "2019-01-01", "popularity": 1}]}))
    respx.get("https://api.themoviedb.org/3/tv/5/watch/providers").mock(return_value=httpx.Response(200, json={"results": {"ES": NETFLIX_ONLY}}))
    found = client.get("/api/tmdb/discover", headers=admin_headers, params={"provider_id": "8,119", "country": "es", "kind": "tv"})
    assert found.status_code == 200 and found.json()[0]["title"] == "Show" and found.json()[0]["platforms"] == ["Netflix"]
    assert client.get("/api/tmdb/discover", headers=admin_headers, params={"provider_id": "0,x"}).status_code == 422


@respx.mock
def test_availability_lists_the_platforms_of_many_titles_and_skips_the_ones_that_fail(client, admin_headers):
    _configure_tmdb(client, admin_headers)
    respx.get("https://api.themoviedb.org/3/movie/603/watch/providers").mock(return_value=httpx.Response(200, json={"results": {"ES": ES}}))
    respx.get("https://api.themoviedb.org/3/tv/1396/watch/providers").mock(return_value=httpx.Response(404))
    body = {"country": "es", "titles": [{"id": 603, "kind": "movie"}, {"id": 603, "kind": "movie"}, {"id": 1396, "kind": "tv"}]}
    out = client.post("/api/tmdb/availability", headers=admin_headers, json=body)
    assert out.status_code == 200
    assert [p["id"] for p in out.json()["movie:603"]] == [8, 149, 2, 3] and "tv:1396" not in out.json()
    assert client.post("/api/tmdb/availability", headers=admin_headers, json={"country": "ESP", "titles": []}).status_code == 422

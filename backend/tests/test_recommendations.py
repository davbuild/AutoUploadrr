import httpx
import respx

from app.uploader.models import MediaKind
from app.uploader.tmdb import TmdbClient
from tests.test_tmdb_search import KEY, _configure_tmdb


def _m(id_, title, date="2001-05-05", pop=1.0, poster="/p.jpg"):
    return {"id": id_, "title": title, "release_date": date, "popularity": pop, "poster_path": poster, "overview": "Plot."}


@respx.mock
async def test_recommendations_use_tmdb_recommendations_and_keep_the_panel_shape():
    respx.get("https://api.themoviedb.org/3/movie/603/recommendations").mock(
        return_value=httpx.Response(200, json={"results": [_m(1, "A"), _m(2, "B", poster=None)]}))
    out = await TmdbClient(KEY).recommendations(MediaKind.MOVIE, 603)
    assert out[0] == {"id": 1, "kind": "movie", "title": "A", "year": 2001, "overview": "Plot.", "poster_url": "https://image.tmdb.org/t/p/w92/p.jpg"}
    assert out[1]["poster_url"] is None and all("_popularity" not in r for r in out)


@respx.mock
async def test_without_recommendations_the_similar_list_is_used_and_the_count_is_capped():
    respx.get("https://api.themoviedb.org/3/tv/1396/recommendations").mock(return_value=httpx.Response(200, json={"results": []}))
    similar = respx.get("https://api.themoviedb.org/3/tv/1396/similar").mock(
        return_value=httpx.Response(200, json={"results": [{"id": n, "name": f"S{n}", "first_air_date": "2010-01-01"} for n in range(30)]}))
    out = await TmdbClient(KEY).recommendations(MediaKind.TV, 1396)
    assert similar.called and len(out) == 12 and out[0]["kind"] == "tv" and out[0]["title"] == "S0"


@respx.mock
async def test_trending_mixes_movies_and_series_and_drops_people():
    respx.get("https://api.themoviedb.org/3/trending/all/week").mock(return_value=httpx.Response(200, json={"results": [
        {**_m(1, "Movie"), "media_type": "movie"}, {"id": 2, "name": "Show", "first_air_date": "2020-02-02", "media_type": "tv"},
        {"id": 3, "name": "Somebody", "media_type": "person"}]}))
    out = await TmdbClient(KEY).trending()
    assert [(r["kind"], r["title"]) for r in out] == [("movie", "Movie"), ("tv", "Show")]


@respx.mock
async def test_trending_of_one_kind_asks_that_endpoint():
    route = respx.get("https://api.themoviedb.org/3/trending/tv/week").mock(return_value=httpx.Response(200, json={"results": [
        {"id": 5, "name": "Only show", "first_air_date": "2019-01-01"}]}))
    assert [r["kind"] for r in await TmdbClient(KEY).trending(MediaKind.TV)] == ["tv"] and route.called


@respx.mock
def test_endpoints_need_login_and_a_key_and_validate(client, admin_headers):
    for path in ("/api/tmdb/recommendations?id=603", "/api/tmdb/trending"):
        assert client.get(path).status_code == 401
        assert client.get(path, headers=admin_headers).status_code == 409                      # no TMDb key yet
    _configure_tmdb(client, admin_headers)
    respx.get("https://api.themoviedb.org/3/movie/603/recommendations").mock(return_value=httpx.Response(200, json={"results": [_m(1, "A")]}))
    respx.get("https://api.themoviedb.org/3/trending/all/week").mock(return_value=httpx.Response(200, json={"results": []}))
    assert client.get("/api/tmdb/recommendations?id=603", headers=admin_headers).json()[0]["title"] == "A"
    assert client.get("/api/tmdb/trending", headers=admin_headers).json() == []
    for bad in ("/api/tmdb/recommendations?id=0", "/api/tmdb/recommendations?id=1&kind=any", "/api/tmdb/trending?kind=music"):
        assert client.get(bad, headers=admin_headers).status_code == 422


@respx.mock
def test_unknown_titles_and_tmdb_failures_are_reported(client, admin_headers):
    _configure_tmdb(client, admin_headers)
    respx.get("https://api.themoviedb.org/3/movie/1/recommendations").mock(return_value=httpx.Response(404))
    assert client.get("/api/tmdb/recommendations?id=1", headers=admin_headers).status_code == 404
    respx.get("https://api.themoviedb.org/3/trending/all/week").mock(return_value=httpx.Response(500))
    assert client.get("/api/tmdb/trending", headers=admin_headers).status_code == 502


# ---- only the titles that are on a platform -------------------------------------------------------------------------

def _providers(**groups):
    return httpx.Response(200, json={"results": {"ES": {"link": "https://x", **{g: [{"provider_id": i, "provider_name": n} for i, n in enumerate(names)] for g, names in groups.items()}}}})


@respx.mock
async def test_titles_get_their_platforms_and_the_ones_without_any_can_be_dropped():
    respx.get("https://api.themoviedb.org/3/trending/all/week").mock(return_value=httpx.Response(200, json={"results": [
        {**_m(1, "On Netflix"), "media_type": "movie"}, {**_m(2, "Nowhere"), "media_type": "movie"}, {**_m(3, "Only to rent"), "media_type": "movie"}]}))
    respx.get("https://api.themoviedb.org/3/movie/1/watch/providers").mock(return_value=_providers(flatrate=["Netflix", "Max"], rent=["Apple TV", "Netflix"]))
    respx.get("https://api.themoviedb.org/3/movie/2/watch/providers").mock(return_value=httpx.Response(200, json={"results": {"FR": {"flatrate": [{"provider_name": "Canal"}]}}}))
    respx.get("https://api.themoviedb.org/3/movie/3/watch/providers").mock(return_value=_providers(rent=["Apple TV"]))
    client = TmdbClient(KEY)
    everything = await client.with_platforms(await client.trending(), "ES", only_available=False, limit=12)
    assert [(h["title"], h["platforms"]) for h in everything] == [("On Netflix", ["Netflix", "Max", "Apple TV"]), ("Nowhere", []), ("Only to rent", ["Apple TV"])]
    filtered = await client.with_platforms(await client.trending(), "ES", only_available=True, limit=12)
    assert [h["title"] for h in filtered] == ["On Netflix", "Only to rent"]                    # renting or buying counts as being on a platform


@respx.mock
async def test_a_failed_lookup_keeps_the_title_instead_of_dropping_it_on_a_guess():
    respx.get("https://api.themoviedb.org/3/trending/all/week").mock(return_value=httpx.Response(200, json={"results": [
        {**_m(1, "Unsure"), "media_type": "movie"}, {**_m(2, "Nowhere"), "media_type": "movie"}]}))
    respx.get("https://api.themoviedb.org/3/movie/1/watch/providers").mock(return_value=httpx.Response(500))
    respx.get("https://api.themoviedb.org/3/movie/2/watch/providers").mock(return_value=httpx.Response(200, json={"results": {}}))
    client = TmdbClient(KEY)
    out = await client.with_platforms(await client.trending(), "ES", only_available=True, limit=12)
    assert [(h["title"], h["platforms"]) for h in out] == [("Unsure", None)]


@respx.mock
async def test_provider_answers_are_cached_for_all_countries_of_a_title():
    route = respx.get("https://api.themoviedb.org/3/movie/603/watch/providers").mock(return_value=_providers(flatrate=["Netflix"]))
    client = TmdbClient(KEY)
    await client.watch_providers(MediaKind.MOVIE, 603, "ES", "x")
    await client.watch_providers(MediaKind.MOVIE, 603, "ES", "x")
    await client.watch_providers(MediaKind.MOVIE, 603, "FR", "x")
    assert route.call_count == 1


@respx.mock
def test_endpoints_filter_by_country_and_report_the_platforms(client, admin_headers):
    _configure_tmdb(client, admin_headers)
    respx.get("https://api.themoviedb.org/3/search/movie").mock(return_value=httpx.Response(200, json={"results": [_m(1, "Matrix"), _m(2, "Matrix Lost")]}))
    respx.get("https://api.themoviedb.org/3/search/tv").mock(return_value=httpx.Response(200, json={"results": []}))
    respx.get("https://api.themoviedb.org/3/movie/1/watch/providers").mock(return_value=_providers(flatrate=["Netflix"]))
    respx.get("https://api.themoviedb.org/3/movie/2/watch/providers").mock(return_value=httpx.Response(200, json={"results": {}}))
    everything = client.get("/api/tmdb/search", headers=admin_headers, params={"q": "matrix", "country": "es"}).json()
    assert [(h["title"], h["platforms"]) for h in everything] == [("Matrix", ["Netflix"]), ("Matrix Lost", [])]
    only = client.get("/api/tmdb/search", headers=admin_headers, params={"q": "matrix", "country": "ES", "only_available": "true"}).json()
    assert [h["title"] for h in only] == ["Matrix"]
    plain = client.get("/api/tmdb/search", headers=admin_headers, params={"q": "matrix"}).json()
    assert len(plain) == 2 and "platforms" not in plain[0]                                      # without a country nothing changes
    assert client.get("/api/tmdb/search", headers=admin_headers, params={"q": "matrix", "country": "ESP"}).status_code == 422

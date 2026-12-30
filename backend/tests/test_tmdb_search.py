import httpx
import respx

from app.uploader.models import MediaKind
from app.uploader.tmdb import TmdbClient

KEY = "0123456789abcdef0123456789abcdef"


def _movie(id_, title, date, popularity, poster="/m.jpg", overview="Movie plot."):
    return {"id": id_, "title": title, "release_date": date, "popularity": popularity, "poster_path": poster, "overview": overview}


def _show(id_, name, date, popularity, poster=None):
    return {"id": id_, "name": name, "first_air_date": date, "popularity": popularity, "poster_path": poster, "overview": ""}


@respx.mock
async def test_search_merges_movies_and_series_by_popularity():
    respx.get("https://api.themoviedb.org/3/search/movie").mock(return_value=httpx.Response(200, json={"results": [
        _movie(1, "Black Clover: Sword of the Wizard King", "2023-06-16", 50), _movie(2, "Clover", "2008-01-18", 90)]}))
    respx.get("https://api.themoviedb.org/3/search/tv").mock(return_value=httpx.Response(200, json={"results": [
        _show(3, "Black Clover", "2017-10-03", 200, "/t.jpg")]}))
    out = await TmdbClient(KEY).search("black clover")
    assert [(r["id"], r["kind"]) for r in out] == [(3, "tv"), (2, "movie"), (1, "movie")]
    assert out[0] == {"id": 3, "kind": "tv", "title": "Black Clover", "year": 2017, "overview": "",
                      "poster_url": "https://image.tmdb.org/t/p/w92/t.jpg"}
    assert all("_popularity" not in r for r in out)


@respx.mock
async def test_search_of_one_kind_keeps_tmdb_relevance_order_and_passes_the_year():
    route = respx.get("https://api.themoviedb.org/3/search/movie").mock(return_value=httpx.Response(200, json={"results": [
        _movie(10, "Best match", "2008-04-10", 1), _movie(11, "Popular but worse", "2008-01-01", 999)]}))
    out = await TmdbClient(KEY).search("bunny", MediaKind.MOVIE, year=2008)
    assert [r["id"] for r in out] == [10, 11]                       # not re-sorted by popularity
    assert route.calls.last.request.url.params["year"] == "2008"
    assert respx.calls.call_count == 1                              # the tv endpoint was not asked


@respx.mock
async def test_tv_search_uses_the_series_year_parameter():
    route = respx.get("https://api.themoviedb.org/3/search/tv").mock(return_value=httpx.Response(200, json={"results": []}))
    assert await TmdbClient(KEY).search("x show", MediaKind.TV, year=2017) == []
    assert route.calls.last.request.url.params["first_air_date_year"] == "2017"


@respx.mock
async def test_search_tolerates_odd_results_and_respects_the_limit():
    many = [_movie(i, f"T{i}", "", 1, poster=None, overview=None) for i in range(30)]
    respx.get("https://api.themoviedb.org/3/search/movie").mock(return_value=httpx.Response(200, json={"results": many}))
    out = await TmdbClient(KEY).search("t", MediaKind.MOVIE)
    assert len(out) == 10 and out[0]["year"] is None and out[0]["poster_url"] is None and out[0]["overview"] == ""
    respx.get("https://api.themoviedb.org/3/search/movie").mock(return_value=httpx.Response(200, json={}))
    assert await TmdbClient(KEY).search("t", MediaKind.MOVIE) == []


@respx.mock
async def test_long_overviews_are_shortened():
    respx.get("https://api.themoviedb.org/3/search/movie").mock(return_value=httpx.Response(200, json={"results": [
        _movie(1, "T", "2000-01-01", 1, overview="x" * 1000)]}))
    assert len((await TmdbClient(KEY).search("t", MediaKind.MOVIE))[0]["overview"]) == 240


# ---- endpoint ----------------------------------------------------------------------------------------

def _configure_tmdb(client, headers):
    text = f"config = {{'DEFAULT': {{'tmdb_api': '{KEY}'}}}}"
    assert client.post("/api/settings/import", headers=headers, json={"content": text}).status_code == 200


def test_search_endpoint_needs_login_a_key_and_sane_input(client, admin_headers):
    assert client.get("/api/tmdb/search?q=bunny").status_code == 401
    assert client.get("/api/tmdb/search?q=bunny", headers=admin_headers).status_code == 409     # no TMDb key yet
    _configure_tmdb(client, admin_headers)
    for bad in ("q=a", "q=" + "x" * 121, "q=ok&kind=music", "q=ok&year=1500", "q=ok&year=abc", ""):
        assert client.get(f"/api/tmdb/search?{bad}", headers=admin_headers).status_code == 422, bad


@respx.mock
def test_search_endpoint_returns_candidates_and_maps_errors(client, admin_headers):
    _configure_tmdb(client, admin_headers)
    respx.get("https://api.themoviedb.org/3/search/movie").mock(return_value=httpx.Response(200, json={"results": [
        _movie(10378, "Big Buck Bunny", "2008-04-10", 40)]}))
    respx.get("https://api.themoviedb.org/3/search/tv").mock(return_value=httpx.Response(200, json={"results": []}))
    out = client.get("/api/tmdb/search?q=big buck bunny", headers=admin_headers)
    assert out.status_code == 200 and out.json()[0]["id"] == 10378 and out.json()[0]["kind"] == "movie"
    only_tv = client.get("/api/tmdb/search?q=big buck bunny&kind=tv", headers=admin_headers)
    assert only_tv.json() == []

    respx.get("https://api.themoviedb.org/3/search/movie").mock(return_value=httpx.Response(401))
    bad = client.get("/api/tmdb/search?q=big buck bunny&kind=movie", headers=admin_headers)
    assert bad.status_code == 502 and "API key" in bad.json()["detail"]
    assert KEY not in bad.text

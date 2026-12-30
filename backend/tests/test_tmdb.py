import httpx
import pytest
import respx

from app.uploader.models import MediaKind, MediaMetadata
from app.uploader.tmdb import TmdbClient, TmdbError

V3 = "0123456789abcdef0123456789abcdef"
V4 = "eyJhbGciOiJIUzI1NiJ9.payload.sig"


def _mock_api():
    respx.get("https://api.themoviedb.org/3/search/tv").mock(
        return_value=httpx.Response(200, json={"results": [{"id": 7}]})
    )
    return respx.get("https://api.themoviedb.org/3/tv/7").mock(
        return_value=httpx.Response(
            200,
            json={"name": "Black Clover", "first_air_date": "2017-10-03", "overview": "x",
                  "poster_path": "/p.jpg", "external_ids": {"imdb_id": "tt7441658", "tvdb_id": 331753}},
        )
    )


META = MediaMetadata(kind=MediaKind.TV, title="Black Clover", year=2017)


@respx.mock
async def test_v3_key_goes_in_query_not_header():
    _mock_api()
    out = await TmdbClient(V3).enrich(META)
    search = respx.calls[0].request
    assert search.url.params["api_key"] == V3 and "authorization" not in search.headers
    assert out.tmdb_id == 7 and out.imdb_id == 7441658 and out.poster_url.endswith("/p.jpg")


@respx.mock
async def test_v4_token_goes_in_bearer_header():
    _mock_api()
    await TmdbClient(V4).enrich(META)
    request = respx.calls[0].request
    assert request.headers["authorization"] == f"Bearer {V4}" and "api_key" not in request.url.params


@respx.mock
async def test_401_gives_actionable_message():
    respx.get("https://api.themoviedb.org/3/search/tv").mock(return_value=httpx.Response(401))
    with pytest.raises(TmdbError, match="check it in Settings"):
        await TmdbClient(V3).enrich(META)

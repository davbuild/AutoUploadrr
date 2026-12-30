"""IGDB lookups for games, following Singularity's resolver (igdb_resolver.py).

Authentication is a Twitch app (client id + secret). The title that games.clean_title produced is searched with
the platform filter first, then without it, through a few variants of it, and last through the English name Wikipedia gives it. Every candidate is scored against the
ORIGINAL title, never against a variant: a score of TRUST_SCORE or more on the right platform is a sure match,
MIN_SCORE or more is only a suggestion to confirm in the review step.
"""

from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass, field
from difflib import SequenceMatcher

import httpx

from app.uploader.games import PLATFORMS
from app.uploader.models import MediaMetadata

TOKEN_URL = "https://id.twitch.tv/oauth2/token"
API_URL = "https://api.igdb.com/v4/games"
WIKIPEDIA_API = "https://es.wikipedia.org/w/api.php"
TRUST_SCORE = 0.90
MIN_SCORE = 0.50
BRIDGE_HOP1_MIN = 0.85     # the Wikipedia bridge has to prove each of its two hops, or it is only a suggestion
BRIDGE_HOP2_MIN = 0.90
EXCLUDED_TYPES = {1, 2, 5, 6, 7, 13, 14}   # DLC, expansion, mod, episode, season, pack/add-on, update
WORK_TYPES = {0, 8, 9, 10, 11}             # the game itself, remake, remaster, ...
FIELDS = (
    "name,slug,first_release_date,summary,game_type,version_parent,total_rating_count,platforms.id,platforms.name,"
    "genres.name,involved_companies.company.name,involved_companies.developer,cover.image_id,"
    "screenshots.image_id,videos.video_id"
)
_ROMAN = {"i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6, "vii": 7, "viii": 8, "ix": 9, "x": 10, "xi": 11, "xii": 12, "xiii": 13}
_TRAILING_SEQ = re.compile(r"\b(\d{1,2}|[ivx]{1,4})\s*$", re.I)


class IgdbError(Exception):
    pass


@dataclass
class Match:
    confidence: str                 # "high" | "low" | "none"
    score: float = 0.0
    game: dict | None = None
    candidates: list[dict] = field(default_factory=list)


def _tokens(text: str) -> list[str]:
    words = re.sub(r"[^a-z0-9]+", " ", text.lower()).split()
    return [str(_ROMAN[w]) if w in _ROMAN else w for w in words]


def title_score(query: str, candidate: str) -> float:
    q, c = _tokens(query), _tokens(candidate)
    if not q or not c:
        return 0.0
    ratio = SequenceMatcher(None, " ".join(q), " ".join(c)).ratio()
    contained = sum(1 for w in q if w in c) / len(q)
    coverage = sum(1 for w in c if w in q) / len(c)
    score = max(ratio, (contained + coverage) / 2)
    qn = {w for w in q if w.isdigit()}
    cn = {w for w in c if w.isdigit()}
    if qn and cn and not qn & cn:
        score = min(score, 0.45)
    elif qn and not cn:
        score = min(score, 0.55)
    return score


def title_variants(raw: str) -> list[str]:
    """The base name, then simpler forms of it. A variant that drops a trailing sequence number is never used:
    "Discworld 2" -> "Discworld" would be a false 1.00."""
    base = raw.strip()
    cands = [base, re.sub(r"\s*\([^)]*\)\s*$", "", base), re.sub(r"\s*\[[^\]]*\]\s*$", "", base),
             re.sub(r"[,:;\-_]+", " ", base), re.sub(r"(?<=[a-z])(?=[A-Z])", " ", base)]
    for sep in (" - ", ", ", ": "):
        if sep in base:
            head, _, tail = base.partition(sep)
            cands += [tail, head]
    out: list[str] = []
    for v in cands:
        v = re.sub(r"\s+", " ", v).strip()
        if not v or v in out:
            continue
        if v != base and _TRAILING_SEQ.search(base) and not _TRAILING_SEQ.search(v):
            continue
        out.append(v)
    return out


def _escape(text: str) -> str:
    return text.replace("\\", " ").replace('"', " ")


class IgdbClient:
    def __init__(self, client_id: str, client_secret: str, *, client: httpx.AsyncClient | None = None):
        self._id, self._secret = client_id, client_secret
        self._client = client or httpx.AsyncClient(timeout=15)
        self._owns = client is None
        self._token: str | None = None
        self._expires = 0.0

    async def aclose(self) -> None:
        if self._owns:
            await self._client.aclose()

    async def _auth(self) -> str:
        if self._token and time.time() < self._expires:
            return self._token
        resp = await self._client.post(
            TOKEN_URL, params={"client_id": self._id, "client_secret": self._secret, "grant_type": "client_credentials"})
        if resp.status_code != 200:
            raise IgdbError(f"Twitch rechazó las credenciales de IGDB (HTTP {resp.status_code})")
        data = resp.json()
        self._token = data["access_token"]
        self._expires = time.time() + int(data.get("expires_in", 3600)) - 60
        return self._token

    async def _query(self, body: str) -> list[dict]:
        for attempt in (0, 1):
            headers = {"Client-ID": self._id, "Authorization": f"Bearer {await self._auth()}", "Accept": "application/json"}
            resp = await self._client.post(API_URL, content=body, headers=headers)
            if resp.status_code == 429 and attempt == 0:
                await asyncio.sleep(1)
                continue
            if resp.status_code != 200:
                raise IgdbError(f"IGDB respondió HTTP {resp.status_code}")
            return resp.json()
        return []

    async def search(self, title: str, platform_ids: tuple[int, ...] = (), limit: int = 10) -> list[dict]:
        where = f"where platforms = ({','.join(map(str, platform_ids))}); " if platform_ids else ""
        found = await self._query(f'search "{_escape(title)}"; {where}fields {FIELDS}; limit {limit};')
        return [g for g in found if g.get("game_type") not in EXCLUDED_TYPES]

    async def by_id(self, igdb_id: int) -> dict | None:
        found = await self._query(f"where id = {int(igdb_id)}; fields {FIELDS}; limit 1;")
        return found[0] if found else None

    async def english_title(self, title: str) -> tuple[str, float] | None:
        """The English name of a game known by a Spanish one, through Wikipedia's interlanguage links, and how much the page found
        looks like the title asked for. IGDB's catalogue is English: a Spanish title finds nothing because of the language, not a typo."""
        try:
            resp = await self._client.get(
                WIKIPEDIA_API, headers={"User-Agent": "AutoUploadrr (game metadata lookup)"},
                params={"action": "query", "format": "json", "generator": "search", "gsrsearch": title, "gsrlimit": 5,
                        "prop": "langlinks", "lllang": "en", "lllimit": 5})
            body = resp.json() if resp.status_code == 200 else {}
            pages = (body.get("query") or {}).get("pages") or {} if isinstance(body, dict) else {}
        except (httpx.HTTPError, ValueError):
            return None
        for page in sorted(pages.values(), key=lambda p: p.get("index", 9999)):       # pages come keyed by id, not by relevance
            english = ((page.get("langlinks") or [{}])[0].get("*") or "").strip()
            if english:
                return english, title_score(title, page.get("title", ""))
        return None

    async def _bridge(self, title: str, ids: tuple[int, ...], year: int | None) -> Match:
        bridged = await self.english_title(title)
        if not bridged:
            return Match("none")
        english, hop1 = bridged
        found = await self.search(english, ids) or (await self.search(english) if ids else [])
        if not found:
            return Match("none")
        ranked = sorted(found, key=lambda g: _rank(english, g, year), reverse=True)
        best = ranked[0]
        hop2 = title_score(english, best.get("name", ""))
        on_platform = not ids or bool({p.get("id") for p in best.get("platforms", [])} & set(ids))
        score = hop1 * hop2                  # a product: scoring only the last hop trusts a wrong first one
        if hop1 >= BRIDGE_HOP1_MIN and hop2 >= BRIDGE_HOP2_MIN and on_platform:
            return Match("high", score, best, ranked[:5])
        return Match("low", score, best, ranked[:5]) if score >= MIN_SCORE else Match("none")

    async def resolve(self, title: str, platform: str | None = None, year: int | None = None) -> Match:
        ids = PLATFORMS.get(platform or "", ("", ()))[1]
        for filtered in ([True, False] if ids else [False]):
            for variant in title_variants(title):
                found = await self.search(variant, ids if filtered else ())
                if not found:
                    continue
                ranked = sorted(found, key=lambda g: _rank(title, g, year), reverse=True)
                best = ranked[0]
                score = title_score(title, best.get("name", ""))
                on_platform = not filtered or bool({p.get("id") for p in best.get("platforms", [])} & set(ids))
                if score >= TRUST_SCORE and on_platform:
                    return Match("high", score, best, ranked[:5])
                if score >= MIN_SCORE:
                    return Match("low", score, best, ranked[:5])
        return await self._bridge(title, ids, year)


def _rank(query: str, game: dict, year: int | None) -> tuple:
    released = game.get("first_release_date")
    gap = abs(time.gmtime(released).tm_year - year) if released and year else 99
    return (round(title_score(query, game.get("name", "")), 3), not game.get("version_parent"),
            game.get("game_type") in WORK_TYPES, game.get("total_rating_count") or 0, -gap)


def image_url(image_id: str, size: str = "t_cover_big") -> str:
    return f"https://images.igdb.com/igdb/image/upload/{size}/{image_id}.jpg"


def screenshot_urls(game: dict, limit: int = 6) -> list[str]:
    return [image_url(s["image_id"], "t_screenshot_big") for s in (game.get("screenshots") or [])[:limit] if s.get("image_id")]


def apply_game(meta: MediaMetadata, game: dict) -> MediaMetadata:
    """The IGDB record written onto the release data."""
    companies = [ic["company"]["name"] for ic in game.get("involved_companies") or []
                 if ic.get("developer") and (ic.get("company") or {}).get("name")]
    released = game.get("first_release_date")
    video = next((v["video_id"] for v in game.get("videos") or [] if v.get("video_id")), None)
    cover = (game.get("cover") or {}).get("image_id")
    update = {
        "title": game.get("name") or meta.title, "igdb_id": game.get("id"), "igdb_slug": game.get("slug"),
        "overview": game.get("summary") or meta.overview,
        "genres": [g["name"] for g in game.get("genres") or [] if g.get("name")][:8],
        "companies": companies, "poster_url": image_url(cover) if cover else meta.poster_url,
        "trailer_url": f"https://www.youtube.com/watch?v={video}" if video else meta.trailer_url,
        "year": time.gmtime(released).tm_year if released else meta.year,
    }
    return meta.model_copy(update={k: v for k, v in update.items() if v})

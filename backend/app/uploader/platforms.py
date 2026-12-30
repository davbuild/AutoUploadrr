"""Where to watch a title: TMDb's streaming data (supplied by JustWatch) turned into something the panel can show.

TMDb gives, per country, the platforms that carry a title and one link to a TMDb/JustWatch page that lists them with their own links. It
does not give each platform's own address, so for the best-known platforms a search link for the title is added; it is a search, not a
deep link, and platforms change those addresses from time to time.
"""

from __future__ import annotations

from urllib.parse import quote

# (words in the provider's name, search address with {q} for the title). Matched on whole lowercase words.
_SEARCH = (
    (("netflix",), "https://www.netflix.com/search?q={q}"),
    (("prime", "video"), "https://www.primevideo.com/search?phrase={q}"),
    (("apple", "tv"), "https://tv.apple.com/search?term={q}"),
    (("youtube",), "https://www.youtube.com/results?search_query={q}"),
    (("google", "play"), "https://play.google.com/store/search?q={q}&c=movies"),
    (("filmin",), "https://www.filmin.es/buscar?q={q}"),
    (("max",), "https://play.max.com/search?q={q}"),
)

GROUPS = ("flatrate", "free", "ads", "rent", "buy")      # in the order worth showing: included in a subscription first
IMAGE_BASE = "https://image.tmdb.org/t/p/w92"


def search_url(provider_name: str, title: str) -> str | None:
    words = set(provider_name.lower().replace("+", " ").split())
    for needed, template in _SEARCH:
        if set(needed) <= words:
            return template.format(q=quote(title))
    return None


def shape(raw: dict, country: str, title: str) -> dict:
    """The country's entry of TMDb's /watch/providers answer, normalised. `raw` may be empty when the title is not carried there."""
    out: dict = {"country": country, "link": raw.get("link") or None, "groups": {}}
    for group in GROUPS:
        providers = []
        for p in raw.get(group) or []:
            name = str(p.get("provider_name") or "")
            logo = p.get("logo_path")
            providers.append({
                "id": p.get("provider_id"), "name": name, "logo_url": f"{IMAGE_BASE}{logo}" if logo else None,
                "search_url": search_url(name, title),
            })
        if providers:
            out["groups"][group] = providers
    out["available"] = bool(out["groups"])
    return out

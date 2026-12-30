"""Numbers about past work: how many jobs finished each day, how each tracker did and what goes wrong most.

Pure functions over plain rows so they can be tested without a database; `app/api/settings.py` feeds them from the jobs table.
Dry runs are left out of the upload counts (they never reach a tracker) and days are UTC dates.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

TOP_ERRORS = 5
_URL = re.compile(r"https?://\S+")
_NUMBER = re.compile(r"\d+")
_SPACES = re.compile(r"\s+")


@dataclass
class Row:
    status: str
    dry_run: bool
    created_at: datetime
    updated_at: datetime
    error: str | None
    results: list[dict]


def _aware(moment: datetime) -> datetime:
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def normalize_error(text: str) -> str:
    """The same mistake with different ids, addresses or file names should count as one: strip those and cut the length."""
    text = _SPACES.sub(" ", _NUMBER.sub("#", _URL.sub("<url>", text))).strip()
    return text if len(text) <= 100 else text[:99] + "…"


def overview(rows: list[Row], days: int, now: datetime | None = None) -> dict:
    now = _aware(now or datetime.now(UTC))
    today = now.date()
    start = today - timedelta(days=days - 1)
    per_day: dict[date, dict[str, int]] = {start + timedelta(days=i): {"done": 0, "failed": 0} for i in range(days)}
    trackers: dict[str, dict[str, int]] = {}
    errors: Counter[str] = Counter()
    durations: list[float] = []
    totals = {"done": 0, "failed": 0, "cancelled": 0, "uploads_ok": 0, "uploads_failed": 0}

    for row in rows:
        finished = _aware(row.updated_at)
        if not (start <= finished.date() <= today) or row.status not in {"done", "failed", "cancelled"}:
            continue
        totals[row.status] += 1
        if row.status in {"done", "failed"}:
            per_day[finished.date()][row.status] += 1
        if row.status == "done":
            durations.append((finished - _aware(row.created_at)).total_seconds())
        if row.status == "failed" and row.error:
            errors[normalize_error(row.error)] += 1
        if row.dry_run:
            continue
        for result in row.results or []:
            if result.get("existing"):
                continue                                         # the title was already on the tracker: no upload was tried
            name = str(result.get("tracker") or "?")
            entry = trackers.setdefault(name, {"ok": 0, "failed": 0})
            if result.get("ok"):
                entry["ok"] += 1
                totals["uploads_ok"] += 1
            else:
                entry["failed"] += 1
                totals["uploads_failed"] += 1
                if result.get("error"):
                    errors[f"{name}: {normalize_error(str(result['error']))}"] += 1

    return {
        "days": days,
        "per_day": [{"date": d.isoformat(), **counts} for d, counts in sorted(per_day.items())],
        "per_tracker": sorted(({"tracker": t, **c} for t, c in trackers.items()), key=lambda r: -(r["ok"] + r["failed"])),
        "top_errors": [{"message": m, "count": n} for m, n in errors.most_common(TOP_ERRORS)],
        "totals": {**totals, "avg_done_seconds": round(sum(durations) / len(durations)) if durations else None},
    }

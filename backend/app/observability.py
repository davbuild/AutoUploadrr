"""Looking inside the running server: Prometheus metrics and a readable, scrubbed copy of its log.

Both are built by hand (a text exposition, a ring buffer) so no extra dependency is needed. Neither shows a secret: the log passes
through `redact` before it is stored, and the metrics only carry counts and names.
"""

from __future__ import annotations

import logging
import re
import time
from collections import Counter, deque
from datetime import UTC, datetime

START = time.time()

# ---- the log ring buffer -----------------------------------------------------------------------------------------

_SECRET_PARAM = re.compile(r"(?i)\b(api[_-]?key|apikey|token|access_token|key|passkey|password|passwd|secret|authorization)=([^&\s\"']+)")
_BEARER = re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]{8,}")
_ANNOUNCE = re.compile(r"(?i)(/announce/)[A-Za-z0-9]{8,}")
_BOT = re.compile(r"/bot\d+:[A-Za-z0-9_-]{20,}")
_COOKIE = re.compile(r"(?i)(aur_session=)[^;\s\"']+")
_API_TOKEN = re.compile(r"\baur_[A-Za-z0-9_-]{20,}")


def redact(text: str) -> str:
    """Hide what must never be written to a log or shown in the panel: keys in query strings, bearer tokens, tracker passkeys in
    announce URLs, Telegram bot tokens, API tokens and the session cookie."""
    text = _SECRET_PARAM.sub(r"\1=***", text)
    text = _BEARER.sub(r"\1 ***", text)
    text = _ANNOUNCE.sub(r"\1***", text)
    text = _BOT.sub("/bot***", text)
    text = _COOKIE.sub(r"\1***", text)
    return _API_TOKEN.sub("aur_***", text)


class LogBuffer(logging.Handler):
    """Keeps the last N log records in memory, already scrubbed, for the panel."""

    def __init__(self, capacity: int = 2000):
        super().__init__(level=logging.INFO)
        self.records: deque[dict] = deque(maxlen=capacity)
        self._seq = 0

    def emit(self, record: logging.LogRecord) -> None:
        try:
            message = record.getMessage()
            if record.exc_info:
                message += "\n" + self.formatter.formatException(record.exc_info) if self.formatter else f" ({getattr(record.exc_info[0], '__name__', 'error')})"
            self._seq += 1
            self.records.append({
                "id": self._seq, "at": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="seconds"),
                "level": record.levelname, "logger": record.name, "message": redact(message),
            })
        except Exception:                         # a logging handler must never raise
            self.handleError(record)

    def search(self, *, level: str | None = None, q: str | None = None, limit: int = 200) -> list[dict]:
        floor = logging.getLevelName(level.upper()) if level else logging.NOTSET
        floor = floor if isinstance(floor, int) else logging.NOTSET
        needle = (q or "").lower()
        found = [r for r in self.records if logging.getLevelName(r["level"]) >= floor and (not needle or needle in r["message"].lower() or needle in r["logger"].lower())]
        return found[-limit:][::-1]               # newest first


BUFFER = LogBuffer()
_NOISY = ("uvicorn.access", "httpx", "httpcore")


def install_logging() -> LogBuffer:
    """Attach the buffer to the root logger (once) so the app's own messages and warnings from libraries are kept."""
    root = logging.getLogger()
    if BUFFER not in root.handlers:
        BUFFER.setFormatter(logging.Formatter())
        root.addHandler(BUFFER)
        if root.level == logging.NOTSET or root.level > logging.INFO:
            root.setLevel(logging.INFO)
    for name in _NOISY:
        logging.getLogger(name).setLevel(logging.WARNING)     # every request and every outgoing URL would drown the rest
    return BUFFER


# ---- request counters -------------------------------------------------------------------------------------------

class RequestStats:
    def __init__(self) -> None:
        self.count: Counter[tuple[str, str]] = Counter()      # (method, status class) -> n
        self.seconds_sum = 0.0
        self.seconds_count = 0

    def observe(self, method: str, status: int, seconds: float) -> None:
        self.count[(method if method in {"GET", "POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS"} else "OTHER", f"{status // 100}xx")] += 1
        self.seconds_sum += seconds
        self.seconds_count += 1


class MetricsMiddleware:
    """Counts requests by method and status class and adds up how long they took. Plain ASGI so streaming is untouched; the time of a
    long-lived response such as the live log is when its headers were sent, not how long it stays open."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = time.perf_counter()
        status_holder = {"status": 500}

        async def send_and_note(message) -> None:
            if message["type"] == "http.response.start":
                status_holder["status"] = message["status"]
                scope["app"].state.request_stats.observe(scope["method"], message["status"], time.perf_counter() - started)
            await send(message)

        await self.app(scope, receive, send_and_note)


# ---- the exposition -----------------------------------------------------------------------------------------------

def _label(value: object) -> str:
    return str(value).replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")


def render(*, info: dict, jobs: dict[str, int], results: list[tuple[str, str, int]], queue: dict, disk: tuple[int, int],
           requests: RequestStats, sessions: int) -> str:
    out: list[str] = []

    def metric(name: str, kind: str, help_: str, samples: list[tuple[dict, float | int]]) -> None:
        out.append(f"# HELP {name} {help_}")
        out.append(f"# TYPE {name} {kind}")
        for labels, value in samples:
            tag = "{" + ",".join(f'{k}="{_label(v)}"' for k, v in labels.items()) + "}" if labels else ""
            out.append(f"{name}{tag} {value}")

    metric("aur_info", "gauge", "The running build.", [({"version": info["version"], "commit": info["commit"]}, 1)])
    metric("aur_uptime_seconds", "gauge", "Seconds since the server started.", [({}, round(time.time() - START, 1))])
    metric("aur_jobs", "gauge", "Jobs by status.", [({"status": s}, n) for s, n in sorted(jobs.items())])
    metric("aur_tracker_results", "gauge", "Upload results per tracker over all non-dry-run jobs kept in the history.",
           [({"tracker": t, "result": r}, n) for t, r, n in results])
    metric("aur_queue_waiting", "gauge", "Jobs waiting for a worker.", [({}, queue["waiting"])])
    metric("aur_queue_paused", "gauge", "1 while the queue is paused.", [({}, int(queue["paused"]))])
    metric("aur_stage_active", "gauge", "Jobs inside a limited stage right now.",
           [({"stage": "upload"}, queue["active"]["uploads"])])
    metric("aur_disk_free_bytes", "gauge", "Free space on the disk uploads go to.", [({}, disk[0])])
    metric("aur_disk_total_bytes", "gauge", "Size of the disk uploads go to.", [({}, disk[1])])
    metric("aur_sessions", "gauge", "Open sessions.", [({}, sessions)])
    metric("aur_http_requests_total", "counter", "HTTP requests handled since the start, by method and status class.",
           [({"method": m, "status": s}, n) for (m, s), n in sorted(requests.count.items())])
    metric("aur_http_request_seconds_sum", "counter", "Time spent producing responses (until their headers were sent).", [({}, round(requests.seconds_sum, 6))])
    metric("aur_http_request_seconds_count", "counter", "Responses measured.", [({}, requests.seconds_count)])
    return "\n".join(out) + "\n"

"""Automatic retries for tracker calls that fail for a moment (connection refused, 503, timeouts).

Reading is always safe to repeat. An upload is not: if the request reached the tracker and only the answer was lost, a blind
second POST would publish the release twice. So an upload is repeated straight away only when the tracker certainly never
processed it (no connection, 429, 503); after anything ambiguous (read timeout, 500, 502, 504) the caller first checks whether
the release is already there, and gives up if it cannot tell.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import TypeVar

import httpx

T = TypeVar("T")

TRANSIENT_STATUS = {429, 500, 502, 503, 504}
NOT_PROCESSED_STATUS = {429, 503}          # "slow down" / "unavailable": refused before doing any work
MAX_DELAY = 120.0
CANCEL_TICK = 1.0                          # how often a waiting retry looks at the cancel flag


class Cancelled(Exception):
    """The job was cancelled (while working or while waiting to retry)."""


class TrackerUnavailable(Exception):
    """The tracker answered with a status that usually passes (overloaded, restarting)."""

    def __init__(self, status: int, detail: str):
        super().__init__(f"HTTP {status}: {detail}")
        self.status = status


def classify(exc: BaseException) -> str | None:
    """'safe' (nothing reached the tracker, repeating cannot duplicate), 'ambiguous' (it may have been processed), or None."""
    if isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)):
        return "safe"
    if isinstance(exc, TrackerUnavailable):
        return "safe" if exc.status in NOT_PROCESSED_STATUS else "ambiguous"
    if isinstance(exc, httpx.HTTPStatusError):
        return "safe" if exc.response.status_code in TRANSIENT_STATUS else None
    if isinstance(exc, httpx.TransportError):
        return "ambiguous"
    return None


def reason(exc: BaseException) -> str:
    """Short, address-free description for the log."""
    return str(exc) if isinstance(exc, TrackerUnavailable) else type(exc).__name__


def backoff(delay: float, attempt: int, cap: float = MAX_DELAY) -> float:
    """Wait before repeat number `attempt + 1`: the base delay doubled each time, never more than `cap`."""
    return min(delay * (2**attempt), cap)


async def interruptible_sleep(
    seconds: float,
    is_cancelled: Callable[[], bool],
    *,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    tick: float = CANCEL_TICK,
) -> bool:
    """Wait `seconds` in short steps so a cancel is noticed within `tick`. Returns True if it was cancelled meanwhile."""
    left = seconds
    while left > 0:
        if is_cancelled():
            return True
        step = min(tick, left)
        await sleep(step)
        left -= step
    return is_cancelled()


async def retry_transient(
    call: Callable[[], Awaitable[T]],
    *,
    retries: int,
    delay: float,
    is_transient: Callable[[BaseException], bool],
    on_wait: Callable[[BaseException, int, float], None] | None = None,
    wait: Callable[[float], Awaitable[bool]],
    cap: float = 600.0,
) -> T:
    """Run `call`, repeating it up to `retries` times (doubling wait, capped) while it fails with a transient error.
    `wait(seconds)` sleeps and returns True if the work was cancelled meanwhile, in which case the last error is raised."""
    attempt = 0
    while True:
        try:
            return await call()
        except Exception as exc:
            if attempt >= retries or not is_transient(exc):
                raise
            seconds = backoff(delay, attempt, cap)
            attempt += 1
            if on_wait:
                on_wait(exc, attempt, seconds)
            if await wait(seconds):
                raise


async def retry_call(
    call: Callable[[], Awaitable[T]],
    *,
    retries: int,
    delay: float,
    idempotent: bool,
    verify: Callable[[], Awaitable[T | None]] | None = None,
    on_wait: Callable[[BaseException, int, float], None] | None = None,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> T:
    """Run `call`, repeating transient failures up to `retries` times with a doubling wait.

    For a non-idempotent call, an ambiguous failure is only repeated when `verify()` answers that the work was NOT done
    (returns None); if it reports the work was done, its result is returned instead, and if it cannot tell, the original
    error is raised."""
    attempt = 0
    while True:
        try:
            return await call()
        except Exception as exc:
            kind = classify(exc)
            if kind is None or attempt >= retries:
                raise
            if kind == "ambiguous" and not idempotent:
                if verify is None:
                    raise
                try:
                    done = await verify()
                except Exception:
                    raise exc from None
                if done is not None:
                    return done
            wait = backoff(delay, attempt)
            attempt += 1
            if on_wait:
                on_wait(exc, attempt, wait)
            await sleep(wait)

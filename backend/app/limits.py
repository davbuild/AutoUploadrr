"""How many jobs may be in one stage at once (for example two preparations but a single upload).

The limit is read every time a job asks for a slot, so changing it in Settings takes effect without a restart.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

RECHECK = 5.0      # seconds a waiting job sleeps before re-reading the limit, in case it was raised meanwhile


class StageLimit:
    def __init__(self) -> None:
        self.active = 0
        self._cond = asyncio.Condition()

    def _free(self, limit: int) -> bool:
        return limit <= 0 or self.active < limit           # 0 means no limit

    @asynccontextmanager
    async def hold(self, limit: Callable[[], int], *, on_wait: Callable[[int], None] | None = None) -> AsyncIterator[None]:
        async with self._cond:
            if not self._free(limit()) and on_wait:
                on_wait(limit())
            while not self._free(limit()):
                try:
                    await asyncio.wait_for(self._cond.wait(), RECHECK)
                except TimeoutError:
                    pass
            self.active += 1
        try:
            yield
        finally:
            async with self._cond:
                self.active -= 1
                self._cond.notify_all()

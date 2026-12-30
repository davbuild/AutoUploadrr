"""Stopping the server on purpose so the container's restart policy brings it back."""

from __future__ import annotations

import asyncio
import os
import signal


def _terminate() -> None:
    os.kill(os.getpid(), signal.SIGTERM)       # uvicorn shuts down cleanly on SIGTERM; running jobs are resumed on the next start


def schedule_restart(delay: float = 1.0) -> None:
    """Stop the process after `delay` seconds, long enough for the answer to reach the browser."""
    asyncio.get_running_loop().call_later(delay, _terminate)

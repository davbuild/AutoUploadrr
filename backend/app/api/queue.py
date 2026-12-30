from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from app import audit
from app.api.deps import admin_user, current_user, get_runner
from app.orm import User
from app.runner import JobRunner
from app.settings_store import load_settings, save_settings

router = APIRouter(prefix="/api/queue", tags=["queue"])


@router.get("")
def queue_state(runner: JobRunner = Depends(get_runner), _: User = Depends(current_user)) -> dict:
    return runner.queue_state()


def _set_paused(runner: JobRunner, paused: bool) -> dict:
    cfg = load_settings()
    cfg.queue_paused = paused                  # remembered across restarts: a paused queue stays paused
    save_settings(cfg)
    runner.set_paused(paused)
    return runner.queue_state()


@router.post("/pause")
def pause(request: Request, runner: JobRunner = Depends(get_runner), _: User = Depends(admin_user)) -> dict:
    """Stop starting jobs. What is already running finishes; nothing is cancelled."""
    audit.record("queue.pause", request=request)
    return _set_paused(runner, True)


@router.post("/resume")
def resume(request: Request, runner: JobRunner = Depends(get_runner), _: User = Depends(admin_user)) -> dict:
    audit.record("queue.resume", request=request)
    return _set_paused(runner, False)

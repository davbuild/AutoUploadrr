"""Which build is running. The image is built with the version, commit and date as build arguments (see the Dockerfile and the
release workflow) and they reach the app as environment variables; a build from a plain checkout says "dev"."""

from __future__ import annotations

import os


def info() -> dict:
    return {
        "version": os.environ.get("AUR_VERSION") or "dev",
        "commit": (os.environ.get("AUR_COMMIT") or "")[:12],
        "built": os.environ.get("AUR_BUILT") or "",
    }

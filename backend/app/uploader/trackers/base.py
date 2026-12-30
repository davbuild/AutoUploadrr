from __future__ import annotations

from abc import ABC, abstractmethod

from app.uploader.models import Release, TrackerResult


class Tracker(ABC):
    """One destination. Each tracker family gets a subclass; the pipeline only sees this API."""

    name: str

    async def aclose(self) -> None:  # noqa: B027 - a no-op by default on purpose: most trackers hold nothing to release
        """Release network resources. Default: nothing to release."""

    @abstractmethod
    def announce_url(self) -> str:
        """Personal announce URL to embed in the .torrent."""

    @abstractmethod
    def source_tag(self) -> str | None:
        """Value for the torrent's ``source`` field, so the info hash is unique per tracker."""

    @abstractmethod
    async def find_duplicate(self, release: Release) -> str | None:
        """Return a URL/id of an existing equivalent upload, or None."""

    async def fetch_torrent(self, result: TrackerResult) -> bytes | None:  # noqa: B027 - optional: not every tracker offers it
        """The .torrent as the tracker stores it, once the upload went through, or None when it cannot be fetched. Trackers rewrite what they
        receive (private flag, source), which changes the info hash, so only their copy is accepted by their announce."""
        return None

    @abstractmethod
    async def upload(self, release: Release, *, anonymous: bool = False) -> TrackerResult:
        """Publish ``release`` (its ``torrent_path`` must already be built for this tracker)."""

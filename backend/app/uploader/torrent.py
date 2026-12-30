from __future__ import annotations

import re
from pathlib import Path

from torf import Torrent


def create_torrent(
    content: Path,
    announce_url: str,
    out_path: Path,
    *,
    source_tag: str | None = None,
    piece_size: int | None = None,
    comment: str | None = None,
    only: list[Path] | None = None,
) -> tuple[Path, str]:
    """Build a private ``.torrent`` for ``content`` and return (path, info_hash).

    ``announce_url`` is the tracker's personal announce URL (includes the passkey). Private
    torrents must not have DHT/PEX, which torf handles by setting ``private=True``.
    """
    skip: list[str] = []
    if only is not None and content.is_dir():       # just these files of the folder (the episodes), not what else lies beside them
        wanted = {p.resolve() for p in only}
        skip = [f"^{re.escape(str(Path(content.name) / f.relative_to(content)))}$"
                for f in content.rglob("*") if f.is_file() and f.resolve() not in wanted]
    torrent = Torrent(
        path=content,
        exclude_regexs=skip,
        trackers=[announce_url],
        private=True,
        source=source_tag,
        comment=comment,
        piece_size=piece_size,
        created_by="AutoUploadrr",
    )
    torrent.generate()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    torrent.write(out_path, overwrite=True)
    return out_path, torrent.infohash

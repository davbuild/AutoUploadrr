from __future__ import annotations

import random
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

from app.uploader.mediainfo import duration_seconds, hdr_kind


class ScreenshotError(RuntimeError):
    pass


class BadTime(ScreenshotError, ValueError):
    """A requested instant that is not inside the video: a mistake in the request, not a failure of ffmpeg."""


# HDR frames come out grey and washed out when saved as-is. Map them to SDR (BT.709) with the Hable curve. The input
# transfer and primaries are stated explicitly because many files do not carry them in a way ffmpeg trusts.
_TONEMAP = {
    "PQ": "zscale=tin=smpte2084:min=bt2020nc:pin=bt2020:rin=tv:t=linear:npl=100",
    "HLG": "zscale=tin=arib-std-b67:min=bt2020nc:pin=bt2020:rin=tv:t=linear:npl=100",
}
_TONEMAP_TAIL = "format=gbrpf32le,zscale=p=bt709,tonemap=tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv,format=yuv420p"


def tonemap_filter(kind: str) -> str:
    return f"{_TONEMAP[kind]},{_TONEMAP_TAIL}"


def _spread(duration: float, count: int, randomize: bool) -> list[float]:
    start, end = duration * 0.10, duration * 0.90
    step = (end - start) / max(count, 1)
    return [start + step * (i + (random.uniform(0.1, 0.9) if randomize else 0.5)) for i in range(count)]


def _grab(ffmpeg: str, video: Path, ts: float, target: Path, vf: str | None, optimize: bool) -> subprocess.CompletedProcess:
    command = [ffmpeg, "-y", "-ss", f"{ts:.3f}", "-i", str(video), "-frames:v", "1", "-an"]
    if vf:
        command += ["-vf", vf]
    if optimize:                                            # same pixels, smaller file: strongest zlib, best filter per row
        command += ["-compression_level", "9", "-pred", "mixed"]
    return subprocess.run([*command, str(target)], capture_output=True, text=True, timeout=120)


def _grab_near(ffmpeg: str, video: Path, ts: float, target: Path, vf: str | None, optimize: bool) -> tuple[subprocess.CompletedProcess, float]:
    """Grab at ``ts``; when ffmpeg decodes nothing there (the file is shorter than its header says, e.g. a truncated or still-growing
    download, or the audio outlasts the video) step back a little at a time until a frame comes out."""
    result = _grab(ffmpeg, video, ts, target, vf, optimize)
    for factor in (0.97, 0.92, 0.85, 0.7):
        if result.returncode == 0 and target.exists() and target.stat().st_size > 0:
            break
        target.unlink(missing_ok=True)
        ts = ts * factor
        result = _grab(ffmpeg, video, ts, target, vf, optimize)
    return result, ts


def take_screenshots(
    video: Path,
    out_dir: Path,
    count: int = 4,
    *,
    randomize: bool = False,
    times: list[float] | None = None,
    tonemap: bool = True,
    optimize: bool = False,
    on_note: Callable[[str], None] | None = None,
) -> list[Path]:
    """Grab frames from the video and return the PNG files.

    By default ``count`` frames are spread through the video, skipping the first/last 10%, each from the middle of its slice
    (``randomize`` moves it anywhere inside the slice, so asking again yields different frames). ``times`` are instants in
    seconds and replace that choice. HDR video is tone-mapped to SDR when ``tonemap`` is on; if ffmpeg cannot do it the
    plain frame is taken instead and ``on_note`` says so. ``optimize`` writes smaller PNGs with identical pixels.
    """
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise ScreenshotError("ffmpeg not found on PATH")
    out_dir.mkdir(parents=True, exist_ok=True)
    duration = duration_seconds(video)
    if times:
        outside = [t for t in times if t < 0 or t >= duration - 0.5]
        if outside:
            raise BadTime(f"El instante {clock(outside[0])} no está dentro del vídeo (dura {clock(duration)})")
        stamps = sorted(times)
    else:
        stamps = _spread(duration, count, randomize)

    kind = hdr_kind(video) if tonemap else None
    vf: str | None = tonemap_filter(kind) if kind else None
    shots: list[Path] = []
    for i, ts in enumerate(stamps):
        target = out_dir / f"shot_{i + 1:02d}.png"
        target.unlink(missing_ok=True)
        result, ts = _grab_near(ffmpeg, video, ts, target, vf, optimize)
        if vf and (result.returncode != 0 or not target.exists()):
            if on_note:
                on_note(f"Este ffmpeg no pudo aplicar el tone-mapping HDR; las capturas salen sin convertir ({result.stderr[-120:].strip()})")
            vf = None                                        # once is enough: the rest of the frames go the plain way
            result, ts = _grab_near(ffmpeg, video, ts, target, None, optimize)
        if result.returncode != 0 or not target.exists():
            raise ScreenshotError(f"ffmpeg failed at {ts:.1f}s: {result.stderr[-300:]}")
        shots.append(target)
    if kind and vf and on_note:
        on_note(f"Vídeo HDR ({kind}): las capturas se convirtieron a SDR con tone-mapping")
    return shots


def clock(seconds: float) -> str:
    total = int(seconds)
    h, rest = divmod(total, 3600)
    m, s = divmod(rest, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def parse_times(text: str) -> list[float]:
    """'90, 1:30, 1:02:03.5' -> seconds. Raises ValueError on anything that is not a clock time or a number of seconds."""
    out = []
    for part in text.replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue
        bad = ValueError(f"{part!r} no es un instante válido (usa segundos, mm:ss o h:mm:ss)")
        fields = part.split(":")
        if len(fields) > 3:
            raise bad
        try:
            numbers = [float(f) for f in fields]
        except ValueError:
            raise bad from None
        if any(n < 0 or n != n or n == float("inf") for n in numbers) or any(n >= 60 for n in numbers[1:]):
            raise bad
        seconds = 0.0
        for n in numbers:
            seconds = seconds * 60 + n
        out.append(seconds)
    return out

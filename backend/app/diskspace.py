"""Free-space checks for the folder uploads go to."""

import shutil
from pathlib import Path

GIB = 1024**3


def disk_usage(path: Path) -> shutil._ntuple_diskusage:
    """Usage of the disk that holds `path`, even if the folder does not exist yet (asks its closest existing parent)."""
    probe = path
    while not probe.exists() and probe.parent != probe:
        probe = probe.parent
    return shutil.disk_usage(probe)


def low_space_message(path: Path, min_free_gb: float) -> str | None:
    """Why an upload should not start, or None when it may. 0 turns the guard off; a disk that cannot be read never blocks."""
    if min_free_gb <= 0:
        return None
    try:
        free = disk_usage(path).free
    except OSError:
        return None
    if free >= min_free_gb * GIB:
        return None
    return (f"Quedan {free / GIB:.1f} GB libres en el disco de subidas y el mínimo configurado es {min_free_gb:g} GB. "
            "Libera espacio o baja el mínimo en Ajustes → Cola y espacio, y pulsa Reintentar.")

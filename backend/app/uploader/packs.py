"""Is a season pack complete? Compares the episodes found in the files with the run of numbers they should form and, when
TMDb is known, with how many episodes of that season have aired."""

from __future__ import annotations

MAX_LISTED = 12


def ranges(numbers: list[int]) -> str:
    """[1, 2, 3, 5, 7, 8] -> "1–3, 5, 7–8"; long lists are cut with an ellipsis."""
    runs: list[tuple[int, int]] = []
    for n in sorted(set(numbers)):
        if runs and n == runs[-1][1] + 1:
            runs[-1] = (runs[-1][0], n)
        else:
            runs.append((n, n))
    parts = [str(a) if a == b else f"{a}–{b}" for a, b in runs]
    return ", ".join(parts[:MAX_LISTED]) + ("…" if len(parts) > MAX_LISTED else "")


def pack_warnings(found: dict[int, list[int]], aired: dict[int, int | None] | None = None) -> list[str]:
    """Spanish warnings about gaps, a late start or extra episodes, one set per season present in the files.

    `found` maps season -> episode numbers in the files; `aired` maps season -> how many episodes TMDb says have aired
    (missing or None when unknown, in which case only the gaps inside the run are reported)."""
    aired = aired or {}
    warnings: list[str] = []
    for season in sorted(found):
        have = sorted(set(found[season]))
        if not have:
            continue
        expected = aired.get(season)
        top = max(expected, have[-1]) if expected else have[-1]
        missing = [n for n in range(1, top + 1) if n not in have] if expected else [n for n in range(have[0], have[-1] + 1) if n not in have]
        label = f"la temporada {season}"
        if missing:
            tail = f" (hay {len(have)} de {expected} emitidos según TMDb)" if expected else ""
            warnings.append(f"Faltan episodios en {label}: {ranges(missing)}{tail}.")
        if not expected and have[0] > 1:
            warnings.append(f"{label[0].upper()}{label[1:]} empieza en el episodio {have[0]}: ¿faltan los anteriores?")
        if expected and have[-1] > expected:
            warnings.append(f"Sobran episodios en {label}: TMDb solo tiene {expected} emitidos y el pack llega al {have[-1]}.")
    return warnings

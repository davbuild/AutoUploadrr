"""Game detection, ported from the way Singularity (RawLoadrr) scans games.

Pure functions, no network: decide whether a file or folder is a game, which platform it is for, and what
its search-friendly title is. Order of trust (as in Singularity): what the container says exactly (a serial
in the name, a console marker folder) first, then the file extension, then hints in the name.
"""

from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

# Cartridge / unambiguous console formats: a file with one of these is a game without being told.
GAME_EXTS_AUTO = (
    ".chd", ".gdi", ".scummvm", ".nes", ".fds", ".sfc", ".smc", ".gba", ".gb", ".gbc", ".n64", ".z64", ".v64",
    ".gen", ".smd", ".32x", ".sms", ".gg", ".pce", ".sgx", ".a26", ".a78", ".lnx", ".ws", ".wsc", ".ngp", ".ngc",
    ".d64", ".t64", ".adf", ".nds", ".3ds", ".cia", ".rvz", ".gcz", ".wbfs", ".wua", ".nsp", ".xci", ".nsz",
    ".xcz", ".cso",
)   # .iso/.bin/.cue/.md are ambiguous (Markdown, data discs): only a folder context makes them games
DISC_EXTS = (".chd", ".cue", ".bin", ".gdi", ".iso", ".img", ".ccd", ".rvz", ".gcz", ".cso", ".raw")
SIDECAR_EXTS = (".m3u", ".txt", ".nfo", ".sfv", ".md5", ".jpg", ".jpeg", ".png", ".url", ".xml", ".sqlite")
PARTIAL_EXTS = (".!qb", ".part", ".crdownload", ".!ut", ".aria2")
KNOWN_EXTS = (
    ".zip", ".7z", ".rar", ".iso", ".img", ".chd", ".rvz", ".gcz", ".cue", ".bin", ".pkg", ".exfat", ".nsp", ".xci",
    ".nsz", ".xcz", ".gdi", ".cso", ".pbp", ".wbfs", ".m3u", ".tar", ".tgz",
)   # only these are stripped from a name: "Mr. Driller" or "Game 2.5" keep their dots

BY_EXT = {
    ".nes": "NES", ".fds": "NES", ".sfc": "SNES", ".smc": "SNES", ".n64": "N64", ".z64": "N64", ".v64": "N64",
    ".gb": "GB", ".gbc": "GBC", ".gba": "GBA", ".nds": "NDS", ".3ds": "3DS", ".cia": "3DS", ".gen": "MD",
    ".smd": "MD", ".32x": "32X", ".sms": "SMS", ".gg": "GG", ".gdi": "DC", ".pce": "PCE", ".sgx": "PCE",
    ".a26": "A2600", ".a78": "A7800", ".lnx": "LYNX", ".ws": "WS", ".wsc": "WS", ".ngp": "NGP", ".ngc": "NGP",
    ".d64": "C64", ".t64": "C64", ".adf": "AMIGA", ".scummvm": "SCUMMVM",
    ".rvz": "GC", ".gcz": "GC", ".wbfs": "WII", ".wua": "WIIU",
    ".nsp": "SWITCH", ".xci": "SWITCH", ".nsz": "SWITCH", ".xcz": "SWITCH",
}   # .iso and .bin are left out on purpose: they could be anything
EXT_CONSOLE_ONLY = (".exfat", ".nsp", ".xci", ".nsz", ".xcz", ".rvz", ".gcz", ".wbfs", ".wua", ".cso")

# Serial-number families printed in dump names: the strongest hint after the container itself.
SERIES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("PS5", re.compile(r"(?<![A-Z0-9])(PPSA)[-_ ]?(\d{5})")),
    ("PS4", re.compile(r"(?<![A-Z0-9])(CUSA)[-_ ]?(\d{5})")),
    ("PS3", re.compile(r"(?<![A-Z0-9])(B[LC](?:US|ES|JS|JM|AS|KS)|NP(?:UB|EB|JB|HB|UA|EA|JA))[-_ ]?(\d{5})")),
    ("VITA", re.compile(r"(?<![A-Z0-9])(PCS[A-H]|VCAS)[-_ ]?(\d{5})")),
    ("PSP", re.compile(r"(?<![A-Z0-9])(U[LC](?:US|ES|JS|AS|KS)|NP(?:UH|UG|EH|EG|JH|JG|HH|HG|JJ))[-_ ]?(\d{5})")),
    ("PS2", re.compile(r"(?<![A-Z0-9])(S[CL](?:US|ES|PS|PM|KA|ED|AJ|CS))[-_ ]?(\d{3})[._-]?(\d{2})")),
)
SWITCH_TITLE_ID = re.compile(r"\b(0100[0-9A-Fa-f]{12})\b")

# Weakest hints, read from the name or the parent folders.
PLATFORM_HINTS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("PS5", re.compile(r"PS5|PlayStation[ _-]?5", re.I)), ("PS4", re.compile(r"PS4|PlayStation[ _-]?4", re.I)),
    ("PS3", re.compile(r"PS3|PlayStation[ _-]?3", re.I)), ("PS2", re.compile(r"PS2|PlayStation[ _-]?2", re.I)),
    ("PS1", re.compile(r"PS1|PSX|PSOne|PlayStation[ _-]?1", re.I)), ("PSP", re.compile(r"\bPSP\b", re.I)),
    ("SWITCH", re.compile(r"Switch|\bNSW\b", re.I)), ("XSX", re.compile(r"Xbox ?Series|\bXSX\b", re.I)),
    ("WIIU", re.compile(r"Wii ?U", re.I)), ("WII", re.compile(r"\bWii\b", re.I)),
    ("GC", re.compile(r"Game ?Cube|\bGCN\b", re.I)), ("DC", re.compile(r"Dreamcast", re.I)),
    ("SATURN", re.compile(r"Saturn", re.I)), ("SEGACD", re.compile(r"Mega ?CD|Sega ?CD", re.I)),
    ("ARCADE", re.compile(r"MAME|FBNeo|Arcade", re.I)), ("SNES", re.compile(r"Super Nintendo|SNES|Super Famicom", re.I)),
    ("GBA", re.compile(r"Game ?Boy ?Advance|\bGBA\b", re.I)), ("MD", re.compile(r"Mega ?Drive|Genesis", re.I)),
)
LEADING_TAG = re.compile(r"^\s*\[([^\]]{2,20})\]")

# Noise inside names: regions, languages, years, revisions, discs, versions, dump junk.
_REGION = re.compile(r"(?i)^(?:USA|Europe|Japan|World|Asia|Korea|Spain|France|Germany|Italy|Brazil|Australia)(?:\s*,\s*\w+)*$")
_LANGS = re.compile(r"^(?:En|Fr|De|Es|It|Nl|Pt|Sv|No|Da|Fi|Ja|Ko|Zh|Ru|Pl)(?:\s*[,+]\s*(?:En|Fr|De|Es|It|Nl|Pt|Sv|No|Da|Fi|Ja|Ko|Zh|Ru|Pl))*$")
_YEAR = re.compile(r"^(19[7-9]\d|20[0-4]\d)$")
_GROUP_NOISE = re.compile(
    r"(?i)^(?:rev\s*[\dA-Z]+|(?:disc|disk|cd)\s*\d+(?:\s*of\s*\d+)?|v?\d+(?:\.\d+)+|remake|remaster(?:ed)?|"
    r"(?:sgb|gb|cgb)\s+(?:enhanced|compatible)|unl|proto|beta|demo|sample|pirate|FW\s*\d+(?:\.\d+)*\+?.*|req(?:uires)?\.?\s*FW.*)$"
)
_GROUP = re.compile(r"[(\[]([^()\[\]]*)[)\]]")
_FLAGS = re.compile(r"\[(?:!|[abhnofT]\d?|T-?[A-Za-z]{2}[^\]]*|Add[^\]]*|En Dub[^\]]*)\]")   # No-Intro / GoodTools flags
_VERSION = re.compile(r"(?i)(?:^|[\s_\-.(\[])(v\s?\d{1,2}(?:\.\d{1,3}){1,3}|\d{2}\.\d{3}(?:\.\d{3})?|A\d{4}-V\d{4})(?=$|[\s_\-.)\]])")
_JUNK = re.compile(r"(?i)\b(?:PS[1-5]|PSP|PSX)\s+Dump\b|\bDump\b|\bBP\s*\d\.xx\b|\bbackport\b|\bFake\s*PKG\b|\bDLC\s+Unlocker\b|\bRUS\s+sound\b|_RUS\b")
_EDITION = re.compile(r"(?i)\b(?:deluxe|gold|ultimate|complete|definitive|standard|collector'?s|goty|game of the year|director'?s cut)(?:\s+edition|\s+cut)?\b")
_DISC_TAG = re.compile(r"(?i)\s*\((?:disc|disk|cd|track)\s*\d+[^)]*\)")
_TM = re.compile(r"[™®©]")
_ARTICLE = re.compile(r"^(.*?),\s*(The|A|An|El|La|Los|Las)(:.*)?$")   # "Legend of Zelda, The" -> "The Legend of Zelda"
_PACK_HINT = re.compile(r"(?i)\((?:[A-Z]\s*-\s*[A-Z]|\d+\s*of\s*\d+)\)|(?:best[\s_-]?set|full[\s_-]?set|romset|collection|colecci[oó]n)")
_VIDEO_EXTS = (".mkv", ".mp4", ".avi", ".ts", ".m2ts", ".m4v", ".mov", ".wmv")


# Kinds of dump a name can carry in its (..) / [..] groups. Tracker uploads can leave some of them out (Settings); the key is what is stored.
VARIANTS: tuple[tuple[str, str, re.Pattern[str]], ...] = (
    ("alpha", "Alpha", re.compile(r"(?i)^alpha(?:\s*\d+)?(?![a-z]).*$")),
    ("beta", "Beta", re.compile(r"(?i)^(?:closed\s+|open\s+)?beta(?:\s*\d+)?(?![a-z]).*$")),
    ("proto", "Proto", re.compile(r"(?i)^(?:possible\s+)?proto(?:type)?(?:\s*\d+)?(?![a-z]).*$")),
    ("preview", "Preview / Pre-release", re.compile(r"(?i)^(?:preview|pre-?release|pre-?production|unreleased|unfinished|early(?:\s+build)?|work\s+in\s+progress|wip)(?![a-z]).*$")),
    ("sample", "Sample", re.compile(r"(?i)^sample(?:r)?(?![a-z]).*$")),
    ("demo", "Demo / Auto Demo", re.compile(r"(?i)^(?:(?:auto|tech|playable|rolling|kiosk|promo(?:tional)?)\s+)?demo(?:\s+disc)?(?![a-z]).*$")),
    ("kiosk", "Kiosk", re.compile(r"(?i)^(?:kiosk|store\s+demo|demo\s+kiosk)(?![a-z]).*$")),
    ("trial", "Trial / Taikenban", re.compile(r"(?i)^(?:trial|taikenban|evaluation)(?![a-z]).*$")),
    ("test", "Test / Debug / Dev", re.compile(r"(?i)^(?:test|debug|dev(?:elopment)?|test\s+program|diagnostic|review\s+copy)(?![a-z]).*$")),
    ("switch_online", "Switch Online", re.compile(r"(?i)^(?:nintendo\s+)?switch\s+online(?![a-z]).*$")),
    ("virtual_console", "Virtual Console", re.compile(r"(?i)^virtual\s+console(?![a-z]).*$")),
    ("alt", "Alt", re.compile(r"(?i)^alt(?:\s*\d+)?$")),
    ("rev", "Rev", re.compile(r"(?i)^rev\s*[\dA-Z]+$")),
)
VARIANT_LABELS = {key: label for key, label, _p in VARIANTS}
DEFAULT_SKIPPED_VARIANTS = tuple(VARIANT_LABELS)   # every kind: nothing of these goes up without the person confirming ("Subir de todos modos")


def variants_of(raw: str) -> list[str]:
    """Variant keys found inside the (..) and [..] groups of a name ("Game (USA) (Beta 2)" -> ["beta"]); a plain title word never counts."""
    name = _strip_known_exts(Path(raw).name or raw)
    found: list[str] = []
    for group in _GROUP.findall(name):
        for part in re.split(r"\s*,\s*", group.strip()):
            for key, _label, pattern in VARIANTS:
                if key not in found and pattern.match(part):
                    found.append(key)
    return found


@dataclass
class GameInfo:
    title: str
    platform: str | None = None     # short key ("PS4", "SNES", ...) or None when nothing pointed to one
    reason: str = ""                # why it was taken for a game
    is_pack: bool = False           # a romset / collection, not a single game
    extras: dict[str, str] = field(default_factory=dict)   # year, region, version, edition, ...
    variants: list[str] = field(default_factory=list)      # "beta", "proto", ... (see VARIANTS)


def _strip_known_exts(name: str) -> str:
    while True:
        low = name.lower()
        ext = next((e for e in KNOWN_EXTS + GAME_EXTS_AUTO if low.endswith(e)), None)
        if ext is None:
            return name
        name = name[: -len(ext)]


def platform_from_serial(text: str) -> tuple[str, str] | None:
    for key, pattern in SERIES:
        found = pattern.search(text)
        if found:
            return key, "".join(found.groups())
    found = SWITCH_TITLE_ID.search(text)
    return ("SWITCH", found.group(1)) if found else None


def platform_from_hints(name: str, parents: tuple[str, ...] = ()) -> str | None:
    """Weakest guess: a leading [TAG], then the name, then the nearest parent folders."""
    tag = LEADING_TAG.match(name)
    for text in ([tag.group(1)] if tag else []) + [name, *parents]:
        for key, pattern in PLATFORM_HINTS:
            if pattern.search(text):
                return key
    return None


def clean_title(raw: str) -> tuple[str, dict[str, str]]:
    """Search-friendly title and what was taken out of it. A trailing sequence number is never removed."""
    extras: dict[str, str] = {}
    name = _TM.sub("", _strip_known_exts(Path(raw).name or raw)).replace("–", " - ").replace("—", " - ")
    name = LEADING_TAG.sub("", name)
    slug = " " not in name.strip() and any(c in name for c in "-_.")   # Some.Game.Name-GROUP: dots are spaces
    for _key, pattern in SERIES:
        name = pattern.sub(" ", name, count=1)
    name = SWITCH_TITLE_ID.sub(" ", name)
    name = _FLAGS.sub(" ", name)

    def group(match: re.Match[str]) -> str:
        inner = match.group(1).strip()
        if _REGION.match(inner):
            extras.setdefault("region", inner)
        elif _LANGS.match(inner):
            extras.setdefault("languages", inner)
        elif _YEAR.match(inner):
            extras.setdefault("year", inner)
        elif _GROUP_NOISE.match(inner):
            if re.match(r"(?i)v?\d+(\.\d+)+$", inner):
                extras.setdefault("version", inner)
        else:
            return match.group(0) if match.group(0)[0] == "(" else " "   # unknown (..) stays, unknown [..] goes
        return " "

    name = _GROUP.sub(group, name)
    version = _VERSION.search(name)
    if version:
        extras["version"] = version.group(1).strip()
        name = _VERSION.sub(" ", name)
    name = _JUNK.sub(" ", name)
    edition = _EDITION.search(name)
    if edition:
        extras["edition"] = edition.group(0)
        name = _EDITION.sub(" ", name)
    if slug:
        name = re.sub(r"[-_.]+", " ", name)
    name = re.sub(r"\(\s*[-_.]*\s*\)", " ", name).replace("_", " ").replace(" - ", ": ")
    name = re.sub(r"\s+", " ", name).strip(" -_.,:")
    name = re.sub(r"(?i)\s+(?:PS[1-5]|PSP|PSX)$", "", name)   # a platform word left at the end of a folder name
    article = _ARTICLE.match(name)
    if article:
        name = f"{article.group(2)} {article.group(1)}{article.group(3) or ''}"
    return name, extras


UPLOAD_EXTS = GAME_EXTS_AUTO + (".zip", ".7z", ".iso", ".cue", ".bin", ".img")   # what the browser upload takes besides videos
_NOINTRO = re.compile(r"\((?:USA|Europe|Japan|World|Asia|Korea|Spain|France|Germany|Italy|Brazil|Australia)[^)]*\)")   # No-Intro / Redump region tag


def _zip_names(path: Path) -> list[str]:
    """What a zip holds (its central directory only, nothing is unpacked); empty when it cannot be read."""
    try:
        with zipfile.ZipFile(path) as z:
            return [n for n in z.namelist() if not n.endswith("/")][:400]
    except (zipfile.BadZipFile, OSError):
        return []


def is_game_file(path: Path) -> bool:
    low = path.name.lower()
    return not low.startswith("._") and low.endswith(GAME_EXTS_AUTO)


ROMSET_MIN = 3
ROMSET_REASON = "ROM set"


def is_game_folder(entries: list[str]) -> str | None:
    """Reason a folder (given as its relative paths) is one game to take whole, else None."""
    parts = [e.replace("\\", "/") for e in entries if not Path(e).name.startswith("._")]
    lower = [p.lower() for p in parts]
    if any(p.startswith("sce_sys/") for p in lower):
        return "sce_sys (PS4/PS5)"
    if any(p.startswith("ps3_game/") for p in lower):
        return "PS3_GAME (PS3)"
    if any(p.startswith("psp_game/") or p.endswith("umd_data.bin") for p in lower):
        return "PSP_GAME (PSP)"
    if any(p.endswith("system.cnf") for p in lower):
        return "SYSTEM.CNF (PS1/PS2)"
    if any(p.endswith(".exfat") for p in lower):
        return ".exfat (PS5)"
    series = {s[0] for s in (platform_from_serial(Path(p).name) for p in parts if p.lower().endswith(".pkg")) if s}
    if series:
        return "PSN .pkg"
    real = [p for p in lower if not p.endswith(SIDECAR_EXTS)]
    discs = [p for p in real if p.endswith(DISC_EXTS)]
    if len(discs) >= 2 and len(discs) == len(real):
        bases = {_DISC_TAG.sub("", Path(p).stem) for p in discs}
        if len(bases) == 1:
            return "multi-disc"
    if any(p.endswith(EXT_CONSOLE_ONLY) for p in lower):
        return "console image"
    roms = [p for p in real if p.endswith(GAME_EXTS_AUTO)]
    if len(roms) >= ROMSET_MIN and len(roms) == len(real):
        return ROMSET_REASON                       # a folder of ROMs of one system: a set, uploaded whole
    return None


def has_video(entries: list[str]) -> bool:
    return any(e.lower().endswith(_VIDEO_EXTS) for e in entries)


def analyze(path: Path, entries: list[str] | None = None) -> GameInfo | None:
    """GameInfo when `path` (a file, or a folder with its relative `entries`) is a game, else None."""
    name = path.name
    if name.lower().endswith(PARTIAL_EXTS):
        return None
    parents = tuple(p.name for p in list(path.parents)[:3] if p.name)
    if entries is None and path.suffix.lower() in (".zip", ".7z"):
        # An archive is a game by what it holds (zip: read from its directory) or, when it cannot be read (7z), by a No-Intro region tag.
        inner = [n for n in _zip_names(path) if not n.lower().endswith(SIDECAR_EXTS)] if path.suffix.lower() == ".zip" else []
        ext = next((Path(n).suffix.lower() for n in inner if is_game_file(Path(n))), None)
        if inner and (ext is None or has_video(inner)) or not inner and not _NOINTRO.search(name):
            return None
        reason, platform = ("zip con " + ext, BY_EXT.get(ext)) if ext else ("nombre No-Intro", None)
    elif entries is None:
        if not is_game_file(path):
            return None
        reason = f"extension {path.suffix.lower()}"
        platform = BY_EXT.get(path.suffix.lower())
    else:
        folder_reason = is_game_folder(entries)
        if folder_reason is None or (has_video(entries) and "console" not in folder_reason and "multi" not in folder_reason):
            return None
        reason = folder_reason
        platform = None
        for entry in entries:
            found = platform_from_serial(entry)
            ext = BY_EXT.get(Path(entry).suffix.lower())
            if found or ext:
                platform = found[0] if found else ext
                break
        if platform is None and "PS3" in reason:
            platform = "PS3"
        elif platform is None and "sce_sys" in reason:
            platform = "PS4"
        elif platform is None and "PSP" in reason:
            platform = "PSP"
    serial = platform_from_serial(name)
    if serial:
        platform = serial[0]
    platform = platform or platform_from_hints(name, parents)
    title, extras = clean_title(name)
    return GameInfo(title=title, platform=platform, reason=reason, is_pack=bool(_PACK_HINT.search(name)) or reason == ROMSET_REASON, extras=extras,
                    variants=variants_of(name))


# Short platform key -> (display name, IGDB platform ids). Empty ids = no platform filter in IGDB.
PLATFORMS: dict[str, tuple[str, tuple[int, ...]]] = {
    "PS1": ("PlayStation", (7,)), "PS2": ("PlayStation 2", (8,)), "PS3": ("PlayStation 3", (9,)),
    "PS4": ("PlayStation 4", (48,)), "PS5": ("PlayStation 5", (167,)), "PSP": ("PlayStation Portable", (38,)),
    "VITA": ("PlayStation Vita", (46,)), "SWITCH": ("Nintendo Switch", (130, 508)), "XBOX": ("Xbox", (11,)),
    "X360": ("Xbox 360", (12,)), "XONE": ("Xbox One", (49,)), "XSX": ("Xbox Series X|S", (169,)),
    "GC": ("Nintendo GameCube", (21,)), "WII": ("Wii", (5,)), "WIIU": ("Wii U", (41,)), "3DS": ("Nintendo 3DS", (37,)),
    "NDS": ("Nintendo DS", (20,)), "GB": ("Game Boy", (33,)), "GBC": ("Game Boy Color", (22,)),
    "GBA": ("Game Boy Advance", (24,)), "NES": ("Nintendo Entertainment System", (18,)),
    "SNES": ("Super Nintendo", (19,)), "N64": ("Nintendo 64", (4,)), "DC": ("Dreamcast", (23,)),
    "SATURN": ("Sega Saturn", (32,)), "SEGACD": ("Sega CD", (78,)), "MD": ("Sega Mega Drive", (29,)),
    "32X": ("Sega 32X", (30,)), "SMS": ("Sega Master System", (64,)), "GG": ("Sega Game Gear", (35,)),
    "PCE": ("PC Engine", (86,)), "NEOGEO": ("Neo Geo", (79, 80)), "ARCADE": ("Arcade", (52,)),
    "A2600": ("Atari 2600", (59,)), "A7800": ("Atari 7800", (60,)), "LYNX": ("Atari Lynx", (61,)),
    "WS": ("WonderSwan", (57,)), "NGP": ("Neo Geo Pocket", (119,)), "C64": ("Commodore 64", (15,)),
    "AMIGA": ("Amiga", (16,)), "PC": ("PC", (6,)), "SCUMMVM": ("ScummVM", ()),
}


# How games are filed on a tracker: the category by GROUP, the type by PLATFORM. The default grouping is Singularity's for
# NOBS ("retro" up to the 5th generation plus Dreamcast; consoles from the 6th generation; PC); each tracker can move a
# platform to another group in its settings.
# Systems whose games are tiny and uploaded together, one torrent per system (Singularity's "arcade" and "cartucho" classes); every other
# system goes one torrent per game.
PACK_PLATFORMS = frozenset({"NEOGEO", "ARCADE", "NES", "SNES", "N64", "GB", "GBC", "GBA", "NDS", "SMS", "MD", "GG", "PCE", "A2600"})

GAME_GROUPS = ("arcade", "consolas", "pc")
GROUP_LABELS = {"arcade": "Arcade / retro", "consolas": "Consolas", "pc": "PC"}
_ARCADE = ("PS1", "SATURN", "N64", "DC", "SEGACD", "PCECD", "NES", "SNES", "GB", "GBC", "GBA", "SMS", "MD", "GG", "PCE", "NEOGEO",
           "ARCADE", "A2600", "SCUMMVM", "32X", "A7800", "LYNX", "WS", "NGP", "C64", "AMIGA")
_CONSOLAS = ("PS2", "GC", "XBOX", "NDS", "PSP", "PS3", "X360", "WII", "VITA", "WIIU", "PS4", "XONE", "SWITCH", "PS5", "XSX", "3DS")
DEFAULT_GROUPS: dict[str, str] = {**dict.fromkeys(_ARCADE, "arcade"), **dict.fromkeys(_CONSOLAS, "consolas"), "PC": "pc"}


def group_of(overrides: dict[str, str], platform_key: str | None) -> str:
    """The group a platform is filed under: this tracker's own choice, else the usual one, else "" (no platform known)."""
    return overrides.get(platform_key or "") or DEFAULT_GROUPS.get(platform_key or "", "")


# Ids NOBS uses (read from its type table on 2026-11-09 by Singularity). A starting point to fill in a tracker's settings, never applied
# on its own: ids differ between sites and change.
NOBS_PRESET: dict[str, dict] = {
    "game_category_ids": {"game": 3, "arcade": 3, "consolas": 9, "pc": 10},
    "game_type_ids": {
        "SCUMMVM": 14, "PC": 16, "PS1": 17, "PS2": 18, "PS3": 19, "PS4": 20, "PS5": 21, "PSP": 22, "VITA": 23, "SWITCH": 24,
        "XBOX": 25, "X360": 26, "XONE": 27, "XSX": 28, "GC": 29, "WII": 30, "WIIU": 31, "DC": 32, "SATURN": 33, "SEGACD": 34,
        "PCECD": 35, "NES": 36, "SNES": 37, "N64": 38, "GB": 39, "GBC": 40, "GBA": 41, "NDS": 42, "SMS": 43, "MD": 44,
        "GG": 45, "PCE": 46, "NEOGEO": 47, "ARCADE": 48, "A2600": 49,
    },
    "game_groups": {},
}

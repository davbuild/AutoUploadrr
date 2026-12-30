"""Connects the AutoUploadrr of the test environment to the other containers: the fake tracker, qBittorrent, Radarr and Sonarr.

The compose file runs it by itself once the app is up (the `setup` service). It can be run again whenever you like, from the host:

    docker compose -f docker-compose.test.yml run --rm setup [--rename] [--auto]

  --rename   Radarr/Sonarr rename the files before every upload
  --auto     tell Radarr/Sonarr by themselves when an upload starts

Each piece is configured on its own: if Radarr or Sonarr are not up yet, the tracker and qBittorrent are still set up and you are told which
piece is missing. The keys and passwords are the made-up test values from docker-compose.test.yml. A TMDB_API_KEY in the environment is saved too.
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request

PANEL = os.environ.get("PANEL", "http://127.0.0.1:8000")
WAIT_FOR_ARR = int(os.environ.get("WAIT_FOR_ARR", "120"))           # seconds to wait for Radarr/Sonarr to answer
ADMIN = {"email": "test@example.com", "password": "test-password-123"}
RADARR = {"url": "http://radarr:7878", "key": "0123456789abcdef0123456789abcde1", "root": "/media/movies"}
SONARR = {"url": "http://sonarr:8989", "key": "0123456789abcdef0123456789abcde2", "root": "/media/tv"}
TRACKER = {"name": "STUB", "base_url": "http://tracker:8099", "api_key": "stub-key", "announce_url": "http://tracker:8099/announce/stubpasskey"}
QBIT = {"host": "http://qbittorrent", "port": 8080, "username": "admin", "password": "adminadmin", "category": "autouploadrr", "tags": [],
        "verify_certificate": False}


class Problem(Exception):
    """Something this piece could not do; the others carry on."""


def call(url: str, method: str = "GET", body: object | None = None, headers: dict | None = None, wait: int = 0) -> object:
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data=data, method=method, headers={"Content-Type": "application/json", **(headers or {})})
    deadline = time.monotonic() + wait
    while True:
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                raw = response.read()
                return json.loads(raw) if raw else None
        except urllib.error.HTTPError as exc:
            raise Problem(f"{method} {url} -> HTTP {exc.code}: {exc.read().decode(errors='replace')[:200]}") from None
        except (urllib.error.URLError, ConnectionError, TimeoutError, OSError) as exc:
            if time.monotonic() >= deadline:
                raise Problem(f"{url} does not answer ({type(exc).__name__})") from None
            time.sleep(3)


def ensure_folders() -> None:
    """The shared folders must exist before Radarr/Sonarr can use them as library folders, and be writable by every program (user 10001)."""
    if not os.path.isdir("/media"):
        return                                                   # not run in a container that mounts the shared folder
    for name in ("downloads", "movies", "tv"):
        path = os.path.join("/media", name)
        try:
            os.makedirs(path, exist_ok=True)
            os.chown(path, 10001, 10001)
        except OSError as exc:                                   # e.g. not root: fine if the folder is already usable
            if not os.access(path, os.W_OK):
                print(f"Folder {path}: not created ({exc.__class__.__name__}). Create test-env/media/{name} on the host.")


def arr(kind: str, program: dict, rename: bool, move: bool, headers: dict) -> dict:
    key = {"X-Api-Key": program["key"]}
    existing = call(f"{program['url']}/api/v3/rootfolder", headers=key, wait=WAIT_FOR_ARR)
    if not any(f.get("path") == program["root"] for f in existing):               # type: ignore[union-attr]
        call(f"{program['url']}/api/v3/rootfolder", "POST", {"path": program["root"]}, key)
    if rename:                                                                       # off by default in both programs: they would rename nothing
        flag = "renameMovies" if kind == "radarr" else "renameEpisodes"
        naming = call(f"{program['url']}/api/v3/config/naming", headers=key)
        if not naming[flag]:                                                           # type: ignore[index]
            naming[flag] = True                                                        # type: ignore[index]
            call(f"{program['url']}/api/v3/config/naming/{naming['id']}", "PUT", naming, key)       # type: ignore[index]
            print(f"{kind.capitalize()}: renaming turned on in its Media Management settings")
    probe = call(f"{PANEL}/api/arr/{kind}/test", "POST", {"url": program["url"], "api_key": program["key"]}, headers)
    profile = probe["profiles"][0]["id"]                                           # type: ignore[index]
    print(f"{kind.capitalize()}: {probe['app']} {probe['version']}, library {program['root']}, quality profile #{profile}")   # type: ignore[index]
    return {"url": program["url"], "api_key": program["key"], "quality_profile_id": profile, "rename_before_upload": rename,
            "root_folder": program["root"], "move_to_library": rename and move}


def main() -> int:
    move = "--move" in sys.argv
    rename, auto = "--rename" in sys.argv or move, "--auto" in sys.argv
    try:
        token = call(f"{PANEL}/api/auth/login", "POST", ADMIN, wait=120)["token"]          # type: ignore[index]
    except Problem as exc:
        print(f"Cannot sign in to AutoUploadrr: {exc}")
        return 1
    headers = {"Authorization": f"Bearer {token}"}
    failed: list[str] = []
    ensure_folders()

    def save(label: str, change: dict) -> bool:
        try:
            call(f"{PANEL}/api/settings/general", "PUT", change, headers)
            return True
        except Problem as exc:
            failed.append(label)
            print(f"{label}: NOT configured. {exc}")
            return False

    # the pieces that do not depend on Radarr or Sonarr come first, so a missing program never leaves them out
    try:
        call(f"{PANEL}/api/settings/trackers/{TRACKER['name']}", "PUT",
             {"base_url": TRACKER["base_url"], "api_key": TRACKER["api_key"], "announce_url": TRACKER["announce_url"]}, headers)
        print(f"Tracker: {TRACKER['name']} ({TRACKER['base_url']}) added")
        save("Tracker default", {"default_trackers": [TRACKER["name"]]})
    except Problem as exc:
        failed.append("Tracker")
        print(f"Tracker: NOT configured. {exc}")
    if save("qBittorrent", {"qbit": QBIT}):
        print("qBittorrent: http://qbittorrent:8080 (admin / adminadmin)")
    if os.environ.get("TMDB_API_KEY") and save("TMDb", {"tmdb_api_key": os.environ["TMDB_API_KEY"]}):
        print("TMDb: key saved from TMDB_API_KEY")
    elif not os.environ.get("TMDB_API_KEY"):
        print("TMDb: no key (export TMDB_API_KEY before `up`, or add it in Settings, to get TMDb matches)")

    for kind, program in (("radarr", RADARR), ("sonarr", SONARR)):
        try:
            settings = arr(kind, program, rename, move, headers)
        except Problem as exc:
            failed.append(kind.capitalize())
            print(f"{kind.capitalize()}: NOT configured. {exc}")
            continue
        save(kind.capitalize(), {kind: settings})
    save("Automatic notice", {"arr_auto_add": auto})

    print("\nPanel: http://localhost:8010   user test@example.com   password test-password-123")
    if failed:
        print("Missing: " + ", ".join(failed) + ". Run `docker compose -f docker-compose.test.yml run --rm setup` again when they are up.")
    return 0                                                                           # a missing piece is reported, it does not fail the start


if __name__ == "__main__":
    sys.exit(main())

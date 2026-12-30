"""Runs the whole flow by hand in the test environment: a movie and a series are picked up, moved into the Radarr/Sonarr library, prepared,
approved, uploaded to the fake tracker and seeded in qBittorrent. Needs TMDb configured and `setup --move` run before.

    python test-env/run-flow.py            # makes two sample videos, runs both jobs and prints what happened
"""

import json
import subprocess
import sys
import time
import urllib.request

PANEL = "http://localhost:8010/api"
SAMPLES = {"/media/downloads/inception/Inception.2010.1080p.BluRay.x264-TEST.mkv": "/media/movies",
           "/media/downloads/chernobyl/Chernobyl.S01E01.1080p.WEB-DL.H.264-TEST.mkv": "/media/tv"}


def call(path, method="GET", body=None, headers=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(PANEL + path, data=data, method=method, headers={"Content-Type": "application/json", **(headers or {})})
    with urllib.request.urlopen(req, timeout=30) as r:
        raw = r.read()
        return json.loads(raw) if raw else None


def make_sample(path):
    folder = path.rsplit("/", 1)[0]
    cmd = (f"mkdir -p '{folder}' && ffmpeg -loglevel error -y -f lavfi -i testsrc=duration=8:size=640x360:rate=24 -f lavfi -i sine=frequency=440:duration=8 "
           f"-shortest -c:v libx264 -pix_fmt yuv420p -c:a aac '{path}'")
    subprocess.run(["docker", "exec", "aur-test-app", "sh", "-c", cmd], check=True, env={**__import__("os").environ, "MSYS_NO_PATHCONV": "1"})


def run(headers, source, library):
    job_id = call("/jobs", "POST", {"source": source, "trackers": ["STUB"], "review": True}, headers)["id"]
    print(f"\n== job {job_id}: {source}")
    seen, approved, deadline = 0, False, time.time() + 300
    while time.time() < deadline:
        job = call(f"/jobs/{job_id}", headers=headers)
        events = call(f"/jobs/{job_id}/events", headers=headers)
        for e in events[seen:]:
            print(f"  [{e.get('stage')}] {e.get('message')}")
        seen = len(events)
        if job["status"] == "awaiting_review" and not approved:
            call(f"/jobs/{job_id}/approve", "POST", {}, headers)
            approved = True
        if job["status"] in ("done", "failed", "cancelled"):
            out = job.get("output_path") or ""
            ok = job["status"] == "done" and out.startswith(library + "/")
            print(f"  {'OK' if ok else 'FAILED'}: {job['status']} -> {out} {job.get('error') or ''}")
            return ok
        time.sleep(2)
    print("  TIMEOUT")
    return False


if __name__ == "__main__":
    token = call("/auth/login", "POST", {"email": "test@example.com", "password": "test-password-123"})["token"]
    auth = {"Authorization": f"Bearer {token}"}
    results = []
    for path, library in SAMPLES.items():
        make_sample(path)
        results.append(run(auth, path, library))
    sys.exit(0 if all(results) else 1)

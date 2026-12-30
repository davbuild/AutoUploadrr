from app.db import session_scope
from app.orm import Job, JobStatus


def _add(created_by: int, source: str, *, status=JobStatus.DONE, title: str | None = None, name: str | None = None) -> int:
    release = {"name": name, "meta": {"title": title}} if name or title else None
    with session_scope() as db:
        job = Job(created_by=created_by, source=source, trackers=["FAKE"], status=status.value, release=release)
        db.add(job)
        db.flush()
        return job.id


def _me(client, headers) -> int:
    return client.get("/api/auth/me", headers=headers).json()["id"]


def _ids(resp) -> list[int]:
    assert resp.status_code == 200, resp.text
    return [j["id"] for j in resp.json()]


def test_paging_reports_the_total_and_keeps_newest_first(client, admin_headers):
    me = _me(client, admin_headers)
    made = [_add(me, f"/media/file{i}.mkv") for i in range(7)]
    page1 = client.get("/api/jobs?limit=3", headers=admin_headers)
    assert _ids(page1) == made[::-1][:3] and page1.headers["x-total-count"] == "7"
    page2 = client.get("/api/jobs?limit=3&offset=3", headers=admin_headers)
    assert _ids(page2) == made[::-1][3:6] and page2.headers["x-total-count"] == "7"
    last = client.get("/api/jobs?limit=3&offset=6", headers=admin_headers)
    assert _ids(last) == [made[0]]
    assert _ids(client.get("/api/jobs?limit=3&offset=50", headers=admin_headers)) == []   # past the end: empty, not an error
    assert client.get("/api/jobs?offset=-1", headers=admin_headers).status_code == 422
    assert client.get("/api/jobs?limit=0", headers=admin_headers).status_code == 422


def test_search_matches_source_release_name_title_and_number(client, admin_headers):
    me = _me(client, admin_headers)
    a = _add(me, "/media/downloads/Black.Clover.S01E36.mkv")
    b = _add(me, "https://youtube.com/watch?v=abc", name="Big.Buck.Bunny.2008.1080p", title="Big Buck Bunny")
    c = _add(me, "/media/x.mkv", title="La película del año")
    assert _ids(client.get("/api/jobs?q=black clover", headers=admin_headers)) == []       # not a substring: dots in the file name
    assert _ids(client.get("/api/jobs?q=Black.Clover", headers=admin_headers)) == [a]
    assert _ids(client.get("/api/jobs?q=youtube", headers=admin_headers)) == [b]           # in the source
    assert _ids(client.get("/api/jobs?q=1080p", headers=admin_headers)) == [b]             # in the release name
    assert _ids(client.get("/api/jobs?q=BUNNY", headers=admin_headers)) == [b]             # case-insensitive, in the title
    assert _ids(client.get(f"/api/jobs?q=%23{c}", headers=admin_headers)) == [c]           # "#3" finds job 3 (and no other)
    resp = client.get("/api/jobs?q=black.clover", headers=admin_headers)
    assert resp.headers["x-total-count"] == "1"


def test_accents_in_titles_are_searchable(client, admin_headers):
    me = _me(client, admin_headers)
    job = _add(me, "/media/x.mkv", title="La película del año")
    assert _ids(client.get("/api/jobs?q=película", headers=admin_headers)) == [job]


def test_wildcards_typed_by_the_user_are_plain_characters(client, admin_headers):
    me = _me(client, admin_headers)
    plain = _add(me, "/media/plain.mkv")
    percent = _add(me, "/media/100%_done.mkv")
    assert _ids(client.get("/api/jobs?q=%25", headers=admin_headers)) == [percent]         # "%" is not "match everything"
    assert _ids(client.get("/api/jobs?q=_", headers=admin_headers)) == [percent]
    assert plain not in _ids(client.get("/api/jobs?q=%25_", headers=admin_headers))


def test_search_combines_with_the_status_filter_and_the_total(client, admin_headers):
    me = _me(client, admin_headers)
    ok = _add(me, "/media/show.S01.mkv", status=JobStatus.DONE)
    bad = _add(me, "/media/show.S02.mkv", status=JobStatus.FAILED)
    _add(me, "/media/other.mkv", status=JobStatus.FAILED)
    both = client.get("/api/jobs?q=show", headers=admin_headers)
    assert sorted(_ids(both)) == sorted([ok, bad]) and both.headers["x-total-count"] == "2"
    only_failed = client.get("/api/jobs?q=show&status=failed", headers=admin_headers)
    assert _ids(only_failed) == [bad] and only_failed.headers["x-total-count"] == "1"


def test_users_only_see_and_count_their_own_jobs(client, admin_headers):
    admin_id = _me(client, admin_headers)
    _add(admin_id, "/media/secret.mkv")
    client.post("/api/users", headers=admin_headers, json={"email": "u@example.com", "password": "a-long-password-1"})
    token = client.post("/api/auth/login", json={"email": "u@example.com", "password": "a-long-password-1"}).json()["token"]
    user = {"Authorization": f"Bearer {token}"}
    mine = _add(client.get("/api/auth/me", headers=user).json()["id"], "/media/mine.mkv")
    resp = client.get("/api/jobs", headers=user)
    assert _ids(resp) == [mine] and resp.headers["x-total-count"] == "1"
    assert _ids(client.get("/api/jobs?q=secret", headers=user)) == []

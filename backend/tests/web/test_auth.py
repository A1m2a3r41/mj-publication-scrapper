"""Sign-in, sessions and account management."""
import time

import pytest
from fastapi.testclient import TestClient

from conftest import ADMIN, H, wait_final
from mj_web import api


@pytest.fixture
def anon(client):
    """A second browser: same server, no cookies."""
    return TestClient(api.app)


def login(c, user, password):
    return c.post("/api/auth/login", json={"username": user, "password": password}, headers=H)


def test_everything_needs_sign_in(client, anon):
    for path in ("/api/meta", "/api/settings", "/api/stats", "/api/scraping/jobs", "/api/users", "/openapi.json",
                 "/docs", "/api/scraping/jobs/x/download"):
        r = anon.get(path)
        assert r.status_code == 401, path
        assert r.json()["auth_required"] is True
    assert anon.post("/api/scraping/jobs", json={"period": "7d"}, headers=H).status_code == 401
    assert anon.put("/api/settings", json={"browser": "edge"}, headers=H).status_code == 401
    assert anon.get("/api/auth/me").json() == {"user": None, "no_users": False, "refreshable": False}
    with anon.websocket_connect("/ws/scraping/events") as ws:  # accepted, then closed with 4401
        with pytest.raises(Exception):
            ws.receive_json()
    assert client.get("/api/meta").status_code == 200
    assert client.get("/api/auth/me").json()["user"]["username"] == ADMIN[0]


def test_wrong_password_and_throttle(anon):
    assert login(anon, ADMIN[0], "nope-nope-nope").status_code == 401
    assert login(anon, "nobody-here", "nope-nope-nope").status_code == 401
    for _ in range(5):
        login(anon, "victim-user", "guess-guess")
    assert login(anon, "victim-user", "guess-guess").status_code == 429
    api.throttle._fails.clear()


def test_login_logout_and_cookie_flags(anon):
    r = login(anon, ADMIN[0].upper(), ADMIN[1])  # user names are case-insensitive
    assert r.status_code == 200 and r.json()["user"]["is_admin"]
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    assert anon.get("/api/stats").status_code == 200
    assert anon.post("/api/auth/logout", headers=H).status_code == 200
    assert anon.get("/api/stats").status_code == 401


def test_admin_manages_users(client, anon):
    r = client.post("/api/users", json={"username": "Operator1", "password": "short"}, headers=H)
    assert r.status_code == 400  # password too short
    r = client.post("/api/users", json={"username": "Operator1", "password": "operator-pass-1"}, headers=H)
    assert r.status_code == 201 and r.json()["username"] == "operator1" and not r.json()["is_admin"]
    uid = r.json()["id"]
    assert client.post("/api/users", json={"username": "operator1", "password": "operator-pass-1"},
                       headers=H).status_code == 409

    assert login(anon, "operator1", "operator-pass-1").status_code == 200
    assert anon.get("/api/scraping/jobs").status_code == 200       # a user can use the dashboard
    assert anon.get("/api/users").status_code == 403               # but not manage accounts
    assert anon.post("/api/users", json={"username": "x2", "password": "xxxxxxxxxx"}, headers=H).status_code == 403

    # own password: needs the current one
    assert anon.post("/api/auth/password", json={"current_password": "wrong-one", "new_password": "operator-pass-2"},
                     headers=H).status_code == 400
    assert anon.post("/api/auth/password", json={"current_password": "operator-pass-1",
                                                 "new_password": "operator-pass-2"}, headers=H).status_code == 200
    assert anon.get("/api/stats").status_code == 200               # still signed in here

    # an admin reset signs the user out
    assert client.patch(f"/api/users/{uid}", json={"password": "operator-pass-3"}, headers=H).status_code == 200
    assert anon.get("/api/stats").status_code == 401
    assert login(anon, "operator1", "operator-pass-3").status_code == 200

    me = client.get("/api/auth/me").json()["user"]
    assert client.patch(f"/api/users/{me['id']}", json={"is_admin": False}, headers=H).status_code == 409  # last admin
    assert client.delete(f"/api/users/{me['id']}", headers=H).status_code == 409                          # self
    assert client.delete(f"/api/users/{uid}", headers=H).status_code == 204
    assert anon.get("/api/stats").status_code == 401               # removed user: signed out
    assert "operator1" not in {u["username"] for u in client.get("/api/users").json()}


def test_records_are_stored_in_the_database(client, scenario, monkeypatch):
    if api.manager.store.kind != "postgres":
        pytest.skip("set MJ_TEST_DATABASE_URL to test the PostgreSQL store")
    import csv as _csv
    import io as _io
    import json as _json
    from pathlib import Path

    from mj_web import records as rec
    backups: dict[str, bytes] = {}
    original_remove = api.manager._remove_data_files

    def remove_keeping_a_copy(job):  # the test still needs the scraper's bytes to compare the export with
        for f in rec.data_files(job):
            backups[f.name] = f.read_bytes()
        return original_remove(job)
    monkeypatch.setattr(api.manager, "_remove_data_files", remove_keeping_a_copy)

    def run_job():
        r = client.post("/api/scraping/jobs", json={"period": "custom", "date_from": "2026-10-01",
                                                    "date_to": "2026-10-20"}, headers=H)
        job = wait_final(client, r.json()["id"])
        end = time.monotonic() + 20
        while not job.get("files_removed_at") and time.monotonic() < end:
            time.sleep(0.1)
            job = client.get(f"/api/scraping/jobs/{job['id']}").json()
        return job

    scenario("9,3")
    job = run_job()
    info = job["records_db"]
    assert info["count"] == 12 and info["new"] + info["already_stored"] == 12
    seg = job["segments"][0]
    assert seg["csv"] == ""  # with a database the scraper writes only the JSON...
    assert not Path(seg["json"]).exists()  # ...and it is removed once stored
    assert api.manager.store.job_record_count(job["id"]) == 12

    base = f"/api/scraping/jobs/{job['id']}"
    jname = Path(seg["json"]).name
    original = backups[jname]
    r = client.get(f"{base}/download", params={"format": "json"})
    assert r.content == original and jname in r.headers["content-disposition"]        # exact JSON
    # the CSV is what the scraper's CSV writer makes of those records (checked byte for byte against a real
    # scraper CSV in test_api.test_exports_are_exact_and_unique)
    expected_csv = rec.scraper_csv(_json.loads(original))
    name = jname.replace(".json", ".csv")
    r = client.get(f"{base}/download", params={"format": "csv"})
    assert r.content == expected_csv and name in r.headers["content-disposition"]
    assert client.get(f"{base}/records").json()["total"] == 12

    # the same period again: nothing new is stored, and nothing is ever exported twice
    before = client.get("/api/records/summary").json()["total"]
    again = run_job()
    assert again["records_db"]["new"] == 0 and again["records_db"]["already_stored"] == 12
    assert client.get("/api/records/summary").json()["total"] == before
    assert client.get(f"/api/scraping/jobs/{again['id']}/download", params={"format": "csv"}).content == expected_csv
    data = client.get("/api/records/export", params={"format": "csv"}).content
    rows = [{k: (v or None) for k, v in r.items()} for r in _csv.DictReader(_io.StringIO(data.decode("utf-8-sig")))]
    keys = [rec.row_key(r) for r in rows]
    assert len(keys) == len(set(keys)) == before
    assert data.split(b"\r\n")[0] == expected_csv.split(b"\r\n")[0]
    js = _json.loads(client.get("/api/records/export", params={"format": "json", "date_from": "2026-10-01",
                                                                "date_to": "2026-10-20"}).content)
    assert {rec.row_key(r) for r in _json.loads(original)} <= {rec.row_key(r) for r in js}

    # deleting a job with its data keeps records another job also found
    client.delete(f"/api/scraping/jobs/{job['id']}", params={"delete_files": True}, headers=H)
    assert client.get("/api/records/summary").json()["total"] == before
    assert client.get(f"/api/scraping/jobs/{again['id']}/records").json()["total"] == 12

    # settings live in the database too
    client.put("/api/settings", json={"language": "pt"}, headers=H).raise_for_status()
    assert api.manager.store.load_settings()["language"] == "pt"
    client.put("/api/settings", json={"language": "en"}, headers=H).raise_for_status()


def test_pages_redirect_to_sign_in(client, anon):
    from mj_web.paths import STATIC_DIR
    if not (STATIC_DIR / "index.html").is_file():
        pytest.skip("front end not built")
    # signed out: every dashboard page goes to the sign-in page, remembering where it was going
    r = anon.get("/records?job=1", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login?next=%2Frecords%3Fjob%3D1"
    assert anon.get("/", follow_redirects=False).headers["location"] == "/login"
    assert anon.get("/settings", follow_redirects=False).headers["cache-control"] == "no-store"
    r = anon.get("/login")
    assert r.status_code == 200 and "<div id=\"root\">" in r.text
    assert anon.get("/favicon.svg").status_code == 200  # public static files still load
    # signed in: pages load, and /login moves on to the page asked for, never to another site
    assert client.get("/records", follow_redirects=False).status_code == 200
    assert client.get("/login?next=/history", follow_redirects=False).headers["location"] == "/history"
    for evil in ("//evil.example", "/\\evil.example", "https://evil.example", "/login"):
        assert client.get("/login", params={"next": evil}, follow_redirects=False).headers["location"] == "/"

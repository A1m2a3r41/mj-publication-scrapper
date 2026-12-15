"""All stored records with server-side filters and pages, "stored earlier" markers, and clearing every record."""
from pathlib import Path

from fastapi.testclient import TestClient

from conftest import ADMIN, H, wait_final, wait_for
from mj_web import api

CUSTOM = {"period": "custom", "date_from": "2026-11-01", "date_to": "2026-11-25", "pub_type": "commercial"}


def run_job(client):
    r = client.post("/api/scraping/jobs", json=CUSTOM, headers=H)
    assert r.status_code == 201, r.text
    job = wait_final(client, r.json()["id"])
    if api.manager.store.stores_records:  # stored in the database just after the job ends
        job = wait_for(client, job["id"], lambda j: j.get("records_db"))
    return job


def test_all_records_pages_filters_and_clear(client, scenario):
    scenario("30,empty,empty")
    first = run_job(client)
    second = run_job(client)                       # finds the same 30 publications again
    summary = client.get("/api/records/summary").json()
    assert summary["total"] >= 30 and summary["jobs"] >= 1

    # server-side pages: only the asked page is sent; an out-of-range page is clamped
    r = client.get("/api/records", params={"page_size": 7}).json()
    assert r["total"] == summary["total"] and r["pages"] == -(-r["total"] // 7) and len(r["items"]) == 7
    last = client.get("/api/records", params={"page_size": 7, "page": 999}).json()
    assert last["page"] == last["pages"] and 1 <= len(last["items"]) <= 7
    every = client.get("/api/records", params={"page_size": 500}).json()["items"]
    assert len({(i["_job"], i["_row"]) for i in every}) == len(every)   # each record once
    one = every[0]
    found = client.get("/api/records", params={"q": one["nif_nipc"], "page_size": 500}).json()
    assert found["total"] >= 1 and all(one["nif_nipc"] in str(i.values()) for i in found["items"])
    assert client.get("/api/records", params={"pub_type": "no such type"}).json()["total"] == 0
    asc = client.get("/api/records", params={"sort": "publication_date", "order": "asc", "page_size": 500}).json()
    dates = [i["publication_date"] for i in asc["items"] if i["publication_date"]]
    assert dates == sorted(dates)

    # the second job's list says which records an earlier job had already stored
    page = client.get(f"/api/scraping/jobs/{second['id']}/records", params={"page_size": 5}).json()
    assert page["pages"] == -(-page["total"] // 5)
    if api.manager.store.stores_records:
        assert page["stored_earlier"] == 30 and page["items"][0]["_stored_by"]
        assert second["records_db"]["already_stored"] == 30
        assert (client.get(f"/api/scraping/jobs/{first['id']}/records").json()["stored_earlier"]
                == first["records_db"]["already_stored"])  # earlier tests may have stored them already

    # filtered export of all records, in the scraper's format
    data = client.get("/api/records/export", params={"format": "json", "q": one["nif_nipc"]}).content
    assert one["nif_nipc"] in data.decode("utf-8")

    # clearing: admins only, confirmed with their own user name and password
    api.manager.store.create_user("plainuser", api.A.hash_password("plain-user-pass"), False)
    plain = TestClient(api.app)
    plain.post("/api/auth/login", json={"username": "plainuser", "password": "plain-user-pass"}, headers=H)
    assert plain.post("/api/records/clear", json={"username": "plainuser", "password": "plain-user-pass"},
                      headers=H).status_code == 403
    r = client.post("/api/records/clear", json={"username": ADMIN[0], "password": "wrong-password"}, headers=H)
    assert r.status_code == 403 and "Nothing was deleted" in r.json()["detail"]
    r = client.post("/api/records/clear", json={"username": "someone-else", "password": ADMIN[1]}, headers=H)
    assert r.status_code == 403
    assert client.get("/api/records/summary").json()["total"] == summary["total"]
    r = client.post("/api/records/clear", json={"username": ADMIN[0].upper(), "password": ADMIN[1]}, headers=H)
    assert r.status_code == 200, r.text
    after = client.get("/api/records/summary").json()
    assert after["total"] == 0 and after["cleared_at"]
    assert client.get("/api/records").json()["total"] == 0
    for job_id in (first["id"], second["id"]):
        job = client.get(f"/api/scraping/jobs/{job_id}").json()
        assert job["records_cleared_at"] and not job.get("records_db")
        assert not any(Path(s.get(k) or "x").is_file() for s in job["segments"] for k in ("csv", "json"))
        assert client.get(f"/api/scraping/jobs/{job_id}/records").json()["total"] == 0
    api.throttle._fails.clear()


def test_repeats_within_a_job_are_counted_apart_from_earlier_jobs(client):
    """A publication listed on several result pages of ONE job is stored once and reported as 'repeated', not as
    'already stored by an earlier job'."""
    import pytest
    store = api.manager.store
    if not store.stores_records:
        pytest.skip("set MJ_TEST_DATABASE_URL to test the PostgreSQL store")
    from mj_ui.bridge import FIELDS
    def raw(n):
        return {f: f"{f}-{n}" for f in FIELDS} | {"publication_date": "2026-12-14"}
    job = {"id": "repeat-test-job", "status": "completed", "created_at": "2026-12-14T00:00:00+00:00", "request": {}}
    stats = store.import_job_records(job, [(0, [raw(1), raw(2), raw(1), raw(3), raw(2), raw(1)], None)])
    assert stats["rows"] == 6 and stats["new"] == 3 and stats["repeated"] == 3 and stats["already_stored"] == 0
    other = {**job, "id": "repeat-test-job-2"}
    stats = store.import_job_records(other, [(0, [raw(1), raw(4), raw(4)], None)])
    assert stats == {"rows": 3, "new": 1, "already_stored": 1, "repeated": 1}
    store.delete_job("repeat-test-job"), store.delete_job("repeat-test-job-2")
    store.delete_orphan_records()

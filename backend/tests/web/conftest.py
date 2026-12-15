import os
import sys
import tempfile
import time
from pathlib import Path

import pytest

PROJECT = Path(__file__).resolve().parents[2]
TMP = Path(tempfile.mkdtemp(prefix="mj_web_test_"))
# must be set before mj_web is imported: the dashboard's data and output folders go to a temporary folder
os.environ["MJ_WEB_DATA"] = str(TMP / "data")
os.environ["MJ_WEB_OUTPUT"] = str(TMP / "output")
os.environ["MJ_PROJECT_DIR"] = str(PROJECT)
# Never the real database from .env: local JSON files, or PostgreSQL in a throw-away schema when
# MJ_TEST_DATABASE_URL is set (the schema is dropped afterwards).
TEST_DB = os.environ.get("MJ_TEST_DATABASE_URL", "")
TEST_SCHEMA = f"mj_test_{os.getpid()}_{int(time.time())}"
os.environ["DATABASE_URL"] = TEST_DB
os.environ["MJ_DB_SCHEMA"] = TEST_SCHEMA
sys.path.insert(0, str(PROJECT))

from fastapi.testclient import TestClient  # noqa: E402

from mj_web import api, auth, paths  # noqa: E402

paths.SCRAPER = Path(__file__).with_name("fake_scraper.py")
H = {"X-MJ-Dashboard": "1"}
ADMIN = ("admin", "admin-password-1")


@pytest.fixture(scope="session")
def client():
    try:
        with TestClient(api.app) as c:
            api.manager.store.create_user(ADMIN[0], auth.hash_password(ADMIN[1]), True)
            r = c.post("/api/auth/login", json={"username": ADMIN[0], "password": ADMIN[1]}, headers=H)
            assert r.status_code == 200, r.text
            yield c
    finally:
        if TEST_DB:
            import psycopg
            with psycopg.connect(TEST_DB, autocommit=True) as conn:
                conn.execute(f'DROP SCHEMA IF EXISTS "{TEST_SCHEMA}" CASCADE')


@pytest.fixture(autouse=True)
def scenario(monkeypatch):
    def set_(spec: str, row_s: float = 0.01, captcha_s: float = 0.05):
        monkeypatch.setenv("FAKE_SCENARIO", spec)
        monkeypatch.setenv("FAKE_ROW_S", str(row_s))
        monkeypatch.setenv("FAKE_CAPTCHA_S", str(captcha_s))
    set_("5")
    return set_


def wait_for(client, job_id, cond, timeout=30.0):
    end = time.monotonic() + timeout
    job = None
    while time.monotonic() < end:
        job = client.get(f"/api/scraping/jobs/{job_id}").json()
        if cond(job):
            return job
        time.sleep(0.05)
    raise AssertionError(f"condition not met; last state: status={job and job['status']} stage={job and job['stage']}")


def wait_final(client, job_id, timeout=30.0):
    return wait_for(client, job_id, lambda j: j["status"] in ("completed", "incomplete", "interrupted", "failed"),
                    timeout)

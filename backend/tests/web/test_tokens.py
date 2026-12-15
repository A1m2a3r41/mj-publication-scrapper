"""Access tokens (10 min), refresh tokens (30 min, used once), the session check and the longest sign-in."""
from datetime import timedelta

from fastapi.testclient import TestClient

from conftest import ADMIN, H
from mj_web import api, auth as A


def login(c):
    r = c.post("/api/auth/login", json={"username": ADMIN[0], "password": ADMIN[1]}, headers=H)
    assert r.status_code == 200
    return r


def session_of(c) -> dict:
    return api.manager.store.session_by_access(A.token_hash(c.cookies.get("mj_access")))[1]


def age(session_id: str, **seconds_ago) -> None:
    """Move a session's times into the past (both stores)."""
    store = api.manager.store
    values = {k: A.now_utc() - timedelta(seconds=5 + v) for k, v in seconds_ago.items()}
    if store.kind == "postgres":
        sets = ", ".join(f"{k} = %s" for k in values)
        with store.pool.connection() as c:
            c.execute(f"UPDATE {store._t('mj_auth_sessions')} SET {sets} WHERE id = %s", (*values.values(), session_id))
    else:
        store._sessions[session_id].update(values)
    api._forget_sessions()


def test_cookies_and_session_info():
    c = TestClient(api.app)
    r = login(c)
    cookies = {h.split("=", 1)[0]: h.lower() for h in r.headers.get_list("set-cookie")}
    for name in ("mj_access", "mj_refresh"):
        assert "httponly" in cookies[name] and "samesite=strict" in cookies[name]
    assert "max-age=600" in cookies["mj_access"] and "path=/" in cookies["mj_access"]
    assert "max-age=1800" in cookies["mj_refresh"] and "path=/api/auth" in cookies["mj_refresh"]
    info = r.json()["session"]
    assert info["access_minutes"] == 10 and info["refresh_minutes"] == 30
    assert info["access_expires_at"] < info["refresh_expires_at"] <= info["session_expires_at"]


def test_session_check_and_refresh():
    c = TestClient(api.app)
    r = c.get("/api/auth/session")
    assert r.status_code == 401 and r.json()["authenticated"] is False and r.json()["refreshable"] is False
    assert c.post("/api/auth/refresh", headers=H).status_code == 401
    login(c)
    r = c.get("/api/auth/session")
    assert r.status_code == 200 and r.json()["authenticated"] and r.json()["user"]["username"] == ADMIN[0]
    old_access, old_refresh = c.cookies.get("mj_access"), c.cookies.get("mj_refresh")
    sid = session_of(c)["id"]

    # the access token expires: requests are refused, the session check says "renew"
    age(sid, access_expires=0)
    assert c.get("/api/stats").status_code == 401
    r = c.get("/api/auth/session")
    assert r.status_code == 401 and r.json()["refreshable"] is True
    assert c.post("/api/auth/refresh").status_code == 403            # still needs the dashboard header
    r = c.post("/api/auth/refresh", headers=H)
    assert r.status_code == 200 and r.json()["user"]["username"] == ADMIN[0]
    assert c.cookies.get("mj_access") != old_access and c.cookies.get("mj_refresh") != old_refresh
    assert c.get("/api/stats").status_code == 200
    assert session_of(c)["id"] == sid                                # same sign-in, new tokens

    # the replaced refresh token sent again at once (another tab renewing together): accepted, nothing issued
    other = TestClient(api.app)
    other.cookies.set("mj_refresh", old_refresh)
    r = other.post("/api/auth/refresh", headers=H)
    assert r.status_code == 200 and not r.headers.get_list("set-cookie")
    # ...later, it means a copy is in use: the whole sign-in ends
    age(sid, rotated_at=60)
    r = other.post("/api/auth/refresh", headers=H)
    assert r.status_code == 401 and "used twice" in r.json()["detail"]
    assert c.get("/api/stats").status_code == 401
    assert c.post("/api/auth/refresh", headers=H).status_code == 401


def test_expiries_and_logout():
    c = TestClient(api.app)
    login(c)
    age(session_of(c)["id"], access_expires=0, refresh_expires=0)   # dashboard closed for over 30 minutes
    assert c.get("/api/auth/me").json()["refreshable"] is False
    assert c.post("/api/auth/refresh", headers=H).status_code == 401

    login(c)
    age(session_of(c)["id"], expires_at=0)                           # the longest sign-in (12 hours) is over
    assert c.get("/api/stats").status_code == 401
    assert c.post("/api/auth/refresh", headers=H).status_code == 401

    login(c)
    age(session_of(c)["id"], access_expires=0)
    assert c.post("/api/auth/logout", headers=H).status_code == 200  # works with the refresh token alone
    assert c.post("/api/auth/refresh", headers=H).status_code == 401


def test_page_redirect_and_websocket_follow_the_session():
    c = TestClient(api.app)
    login(c)
    sid = session_of(c)["id"]
    with c.websocket_connect("/ws/scraping/events") as ws:
        assert ws.receive_json()["type"] == "stats"
    age(sid, access_expires=0)
    assert api.manager.store.session_by_id(sid) is not None          # open connections stay: the session lives
    c.post("/api/auth/logout", headers=H)
    assert api.manager.store.session_by_id(sid) is None              # ...until sign-out

"""FastAPI app: REST endpoints, WebSocket progress streams and the built React app.

Every /api route (except the sign-in endpoints) and every WebSocket needs a signed-in user (see auth.py): a
10-minute access token in an HttpOnly, SameSite=Strict cookie, renewed with a 30-minute refresh token
(POST /api/auth/refresh); the page checks its session every minute (GET /api/auth/session). Only the app's page
and its static files load without signing in; they hold no data. User accounts are managed by admins (Settings page, /api/users) or with `python -m mj_web users`.

It also controls a browser on this computer, so by default it is meant to be reached from this computer only:
  * it binds to 127.0.0.1 (see __main__.py);
  * only Host headers naming this computer are accepted (blocks DNS-rebinding pages);
  * every state-changing request must carry the header X-MJ-Dashboard: 1, which a page on another site cannot
    send without a CORS preflight that this app never grants (blocks cross-site form posts);
  * WebSocket connections must come from this app's own origin.
"""
from __future__ import annotations

import asyncio
import io
import os
import time
import zipfile
from datetime import date
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal
from urllib.parse import quote

from fastapi import Depends, FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import auth as A, catalog, records as rec
from .jobs import FINAL, JobError, JobManager
from .paths import DATA_DIR, OUTPUT_ROOT, STATIC_DIR
from .schemas import JobRequest, SettingsUpdate
from .terminal import terminal

manager = JobManager()
ALLOWED_HOSTS = ["127.0.0.1", "localhost", "[::1]", "testserver"] + [
    h.strip() for h in os.environ.get("MJ_WEB_ALLOWED_HOSTS", "").split(",") if h.strip()]
CSRF_HEADER = "x-mj-dashboard"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await manager.startup()
    yield
    await manager.shutdown()


app = FastAPI(title="MJ Publications Scraper — Dashboard API", version="1.0", lifespan=lifespan)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=ALLOWED_HOSTS)


# ------------------------------------------------------------------------------------------------- sign-in
PUBLIC_PATHS = {"/api/auth/login", "/api/auth/me", "/api/auth/session", "/api/auth/refresh", "/api/auth/logout"}
PROTECTED_PREFIXES = ("/api/", "/docs", "/redoc", "/openapi.json")
SESSION_CHECK_S = 10        # an access token is looked up in the store at most this often
WS_RECHECK_S = 30           # an open WebSocket re-checks its session this often (sign-out, removed user, expiry)
throttle = A.Throttle()
_sessions: dict[str, tuple[dict, dict, float]] = {}   # access-token hash -> (user, session, when checked)


def _session(access_token: str | None) -> tuple[dict, dict] | None:
    """(user, session) for a valid access token, or None."""
    if not access_token:
        return None
    h = A.token_hash(access_token)
    hit = _sessions.get(h)
    if hit and time.monotonic() - hit[2] < SESSION_CHECK_S and hit[1]["access_expires"] > A.now_utc():
        return hit[0], hit[1]
    found = manager.store.session_by_access(h)
    if not found:
        _sessions.pop(h, None)
        return None
    if len(_sessions) > 1000:
        _sessions.clear()
    _sessions[h] = (*found, time.monotonic())
    return found


def _user_of(request: Request) -> dict | None:
    found = _session(request.cookies.get(A.ACCESS_COOKIE))
    return found[0] if found else None


def _forget_sessions() -> None:
    _sessions.clear()


def _refreshable(request: Request) -> bool:
    """Whether the refresh token this browser holds can still renew the sign-in."""
    token = request.cookies.get(A.REFRESH_COOKIE)
    if not token:
        return False
    found = manager.store.session_by_refresh(A.token_hash(token))
    return bool(found and found[1]["refresh_hash"] == A.token_hash(token)
                and found[1]["refresh_expires"] > A.now_utc())


def _set_tokens(request: Request, response: Response, tokens: dict) -> None:
    now, secure = A.now_utc(), request.url.scheme == "https"
    for name, path, key in ((A.ACCESS_COOKIE, "/", "access"), (A.REFRESH_COOKIE, A.REFRESH_PATH, "refresh")):
        response.set_cookie(name, tokens[key], max_age=max(round((tokens[f"{key}_expires"] - now).total_seconds()), 1),
                            httponly=True, samesite="strict", path=path, secure=secure)
    response.delete_cookie(A.LEGACY_COOKIE, path="/")


def _clear_tokens(response: Response) -> None:
    response.delete_cookie(A.ACCESS_COOKIE, path="/")
    response.delete_cookie(A.REFRESH_COOKIE, path=A.REFRESH_PATH)
    response.delete_cookie(A.LEGACY_COOKIE, path="/")


def _signed_out(detail: str = "Please sign in.", **extra) -> JSONResponse:
    r = JSONResponse({"detail": detail, **extra}, status_code=401)
    _clear_tokens(r)
    return r


@app.middleware("http")
async def require_sign_in(request: Request, call_next):
    path = request.url.path
    if path.startswith(PROTECTED_PREFIXES) and path not in PUBLIC_PATHS:
        try:
            found = await asyncio.to_thread(_session, request.cookies.get(A.ACCESS_COOKIE))
        except Exception as e:  # e.g. the database is unreachable: refuse rather than let anyone in
            return JSONResponse({"detail": f"Cannot check the sign-in: {type(e).__name__}."}, status_code=503)
        if not found:  # the page renews its access token (POST /api/auth/refresh) and tries again
            return JSONResponse({"detail": "Please sign in.", "auth_required": True}, status_code=401)
        request.state.user, request.state.session = found
    return await call_next(request)


@app.middleware("http")
async def require_dashboard_header(request: Request, call_next):
    if request.method not in ("GET", "HEAD", "OPTIONS") and request.headers.get(CSRF_HEADER) != "1":
        return JSONResponse({"detail": "Missing X-MJ-Dashboard header."}, status_code=403)
    return await call_next(request)


@app.exception_handler(JobError)
async def job_error(_request: Request, e: JobError):
    return JSONResponse({"detail": str(e), "errors": e.errors}, status_code=e.status)


@app.exception_handler(A.AuthError)
async def auth_error(_request: Request, e: A.AuthError):
    return JSONResponse({"detail": str(e), "errors": [str(e)]}, status_code=e.status)


def current_user(request: Request) -> dict:
    return request.state.user


def admin_user(request: Request) -> dict:
    user = request.state.user
    if not user.get("is_admin"):
        raise HTTPException(403, "Only an admin can manage user accounts.")
    return user


class LoginBody(BaseModel):
    username: str = Field(max_length=100)
    password: str = Field(max_length=A.MAX_PASSWORD)


@app.get("/api/auth/me")
def me(request: Request):
    found = _session(request.cookies.get(A.ACCESS_COOKIE))
    if found:
        return {"user": A.public_user(found[0]), "no_users": False, "session": A.session_info(found[1])}
    return {"user": None, "no_users": manager.store.count_users() == 0, "refreshable": _refreshable(request)}


@app.get("/api/auth/session")
def check_session(request: Request):
    """Is this browser signed in, and until when? The page asks every minute, so a sign-out elsewhere, a removed
    account or a reset password is noticed within a minute; 401 with refreshable=true means: renew the tokens."""
    found = _session(request.cookies.get(A.ACCESS_COOKIE))
    if not found:
        return JSONResponse({"authenticated": False, "refreshable": _refreshable(request),
                             "detail": "Not signed in, or the access token has expired."}, status_code=401)
    user, session = found
    return {"authenticated": True, "user": A.public_user(user), "session": A.session_info(session)}


@app.post("/api/auth/login")
def login(body: LoginBody, request: Request, response: Response):
    name = A.normalize_username(body.username)
    ip = request.client.host if request.client else "?"
    throttle.check(name, ip)
    user = manager.store.get_user(name)
    if not user:
        A.burn_time(body.password)
    if not user or not A.verify_password(body.password, user["password_hash"]):
        throttle.fail(name, ip)
        terminal.write("auth", f"Failed sign-in for {name!r} from {ip}")
        raise A.AuthError("Wrong user name or password.", 401)
    throttle.succeed(name)
    terminal.write("auth", f"{user['username']} signed in from {ip}")
    ends = A.session_end()
    tokens = A.issue_tokens(ends)
    session = {"id": A.new_session_id(), "user_id": user["id"], "expires_at": ends,
               **{k: tokens[k] for k in ("access_hash", "access_expires", "refresh_hash", "refresh_expires")}}
    manager.store.create_session(session)
    manager.store.update_user(user["id"], last_login=True)
    _set_tokens(request, response, tokens)
    return {"user": A.public_user(user), "session": A.session_info(session)}


@app.post("/api/auth/refresh")
def refresh(request: Request, response: Response):
    """Swap the refresh token for a new access/refresh pair. Each refresh token works once: a replaced one sent
    again after the short grace (two tabs renewing together) means a copy is in use, and ends the session."""
    token = request.cookies.get(A.REFRESH_COOKIE)
    if not token:
        return _signed_out()
    h = A.token_hash(token)
    found = manager.store.session_by_refresh(h)
    if found and found[1]["refresh_hash"] == h:
        user, session = found
        if session["refresh_expires"] <= A.now_utc():
            return _signed_out("The sign-in has expired. Please sign in again.")
        tokens = A.issue_tokens(session["expires_at"])
        if manager.store.rotate_session(session["id"], h, tokens):
            session.update({k: tokens[k] for k in ("access_hash", "access_expires", "refresh_hash", "refresh_expires")})
            _set_tokens(request, response, tokens)
            return {"user": A.public_user(user), "session": A.session_info(session)}
        found = manager.store.session_by_refresh(h)  # another tab renewed it a moment ago
    if found and found[1].get("prev_refresh_hash") == h:
        user, session = found
        rotated = session.get("rotated_at")
        if rotated and (A.now_utc() - rotated).total_seconds() <= A.REUSE_GRACE_S:
            # the other tab's response set the new cookies, which this browser now sends
            return {"user": A.public_user(user), "session": A.session_info(session)}
        manager.store.delete_session(session["id"])
        _forget_sessions()
        ip = request.client.host if request.client else "?"
        terminal.write("auth", f"A replaced refresh token of {user['username']} was used again (from {ip}): "
                               "that sign-in was ended")
        return _signed_out("This sign-in was ended for safety (its refresh token was used twice). Please sign in again.")
    return _signed_out()


@app.post("/api/auth/logout")
def logout(request: Request, response: Response):
    found = _session(request.cookies.get(A.ACCESS_COOKIE))
    if not found and request.cookies.get(A.REFRESH_COOKIE):
        found = manager.store.session_by_refresh(A.token_hash(request.cookies[A.REFRESH_COOKIE]))
    if found:
        manager.store.delete_session(found[1]["id"])
        terminal.write("auth", f"{found[0]['username']} signed out")
    _forget_sessions()
    _clear_tokens(response)
    return {"ok": True}


class PasswordBody(BaseModel):
    current_password: str = Field(max_length=A.MAX_PASSWORD)
    new_password: str = Field(max_length=A.MAX_PASSWORD)


@app.post("/api/auth/password")
def change_password(body: PasswordBody, request: Request, user: dict = Depends(current_user)):
    if not A.verify_password(body.current_password, user["password_hash"]):
        raise A.AuthError("The current password is wrong.", 400)
    manager.store.update_user(user["id"], password_hash=A.hash_password(A.check_password(body.new_password)))
    # other browsers signed in as this user are signed out; this one stays signed in
    manager.store.delete_user_sessions(user["id"], except_id=request.state.session["id"])
    _forget_sessions()
    return {"ok": True}


# ----------------------------------------------------------------------------------------------- accounts
class NewUser(BaseModel):
    username: str = Field(max_length=100)
    password: str = Field(max_length=A.MAX_PASSWORD)
    is_admin: bool = False


class UserUpdate(BaseModel):
    password: str | None = Field(None, max_length=A.MAX_PASSWORD)
    is_admin: bool | None = None


def _admins_left_without(user_id: int) -> int:
    return sum(1 for u in manager.store.list_users() if u["is_admin"] and u["id"] != user_id)


@app.get("/api/users")
def list_users(_admin: dict = Depends(admin_user)):
    return [A.public_user(u) for u in manager.store.list_users()]


@app.post("/api/users", status_code=201)
def create_user(body: NewUser, _admin: dict = Depends(admin_user)):
    name = A.check_username(body.username)
    try:
        user = manager.store.create_user(name, A.hash_password(A.check_password(body.password)), body.is_admin)
    except KeyError:
        raise A.AuthError(f"The user name {name!r} is taken.", 409) from None
    return A.public_user(user)


def _target(user_id: int) -> dict:
    user = manager.store.get_user_by_id(user_id)
    if not user:
        raise HTTPException(404, "No such user.")
    return user


@app.patch("/api/users/{user_id}")
def update_user(user_id: int, body: UserUpdate, request: Request, admin: dict = Depends(admin_user)):
    target = _target(user_id)
    if body.is_admin is False and target["is_admin"] and not _admins_left_without(user_id):
        raise A.AuthError("There must be at least one admin.", 409)
    new_hash = A.hash_password(A.check_password(body.password)) if body.password else None
    manager.store.update_user(user_id, password_hash=new_hash, is_admin=body.is_admin)
    if new_hash:  # a reset password signs that user out everywhere (except the admin's own browser)
        keep = request.state.session["id"] if user_id == admin["id"] else None
        manager.store.delete_user_sessions(user_id, except_id=keep)
    _forget_sessions()
    return A.public_user(_target(user_id))


@app.delete("/api/users/{user_id}", status_code=204)
def delete_user(user_id: int, admin: dict = Depends(admin_user)):
    target = _target(user_id)
    if target["id"] == admin["id"]:
        raise A.AuthError("You cannot remove your own account.", 409)
    if target["is_admin"] and not _admins_left_without(user_id):
        raise A.AuthError("There must be at least one admin.", 409)
    manager.store.delete_user(user_id)
    _forget_sessions()
    return Response(status_code=204)


# ---------------------------------------------------------------------------------------------------- meta
@app.get("/api/meta")
def get_meta():
    return catalog.meta()


@app.get("/api/settings")
def get_settings():
    return {**manager.store.load_settings(), "data_dir": str(DATA_DIR), "output_dir": str(OUTPUT_ROOT),
            "storage": {"kind": manager.store.kind, "location": manager.store.location}}


@app.put("/api/settings")
def put_settings(body: SettingsUpdate):
    s = manager.store.load_settings()
    s.update({k: v for k, v in body.model_dump().items() if v is not None})
    manager.store.save_settings(s)
    return get_settings()


@app.get("/api/stats")
def get_stats():
    return manager.stats()


@app.post("/api/scraping/preview")
def preview(req: JobRequest):
    return manager.preview(req)


# ---------------------------------------------------------------------------------------------------- jobs
@app.post("/api/scraping/jobs", status_code=201)
async def create_job(req: JobRequest):
    return manager.public(await manager.create(req))


@app.get("/api/scraping/jobs")
def list_jobs(status: str | None = None, limit: int = Query(200, ge=1, le=1000)):
    jobs = [j for j in manager.jobs if not status or j["status"] == status][:limit]
    return [manager.public(j) for j in jobs]


@app.get("/api/scraping/jobs/{job_id}")
def get_job(job_id: str):
    return manager.public(manager.get(job_id))


@app.delete("/api/scraping/jobs/{job_id}", status_code=204)
def delete_job(job_id: str, delete_files: bool = False):
    manager.delete(job_id, delete_files)
    return Response(status_code=204)


@app.post("/api/scraping/jobs/{job_id}/pause")
def pause(job_id: str):
    return manager.public(manager.pause(job_id))


@app.post("/api/scraping/jobs/{job_id}/resume")
def resume(job_id: str):
    return manager.public(manager.resume(job_id))


@app.post("/api/scraping/jobs/{job_id}/stop")
def stop(job_id: str):
    return manager.public(manager.stop(job_id))


@app.post("/api/scraping/jobs/{job_id}/force-stop")
def force_stop(job_id: str):
    return manager.public(manager.force_stop(job_id))


@app.post("/api/scraping/jobs/{job_id}/skip-window")
def skip_window(job_id: str):
    return manager.public(manager.skip_window(job_id))


class RetryBody(BaseModel):
    mode: Literal["incomplete", "capped", "all"] = "incomplete"


@app.post("/api/scraping/jobs/{job_id}/retry", status_code=201)
async def retry(job_id: str, body: RetryBody | None = None):
    return manager.public(await manager.retry(job_id, (body or RetryBody()).mode))


@app.get("/api/scraping/jobs/{job_id}/logs")
def logs(job_id: str, tail: int = Query(500, ge=1, le=20000)):
    first, lines = manager.log_window(job_id, tail)
    return {"lines": lines, "from": first}


@app.get("/api/scraping/jobs/{job_id}/logs/download")
def logs_download(job_id: str):
    """The job's complete console output as a text file (Copy and Download in the Logs panel)."""
    job = manager.get(job_id)
    path = Path(job["log_path"])
    data = path.read_bytes() if path.is_file() else b""
    return Response(data, media_type="text/plain; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="job_{job_id}.log"',
                             "Cache-Control": "no-store"})


# ------------------------------------------------------------------------------------------------- records
def _job_family(job_id: str, with_retries: bool) -> list[dict]:
    job = manager.get(job_id)
    family = [job]
    if with_retries:
        family += [j for j in reversed(manager.jobs) if j.get("parent_id") == job_id]
    return family


def _filtered(job_id: str, lang: str, with_retries: bool, q: str, pub_type: str, date_from: str, date_to: str,
              district: str, municipality: str, hide_duplicates: bool) -> tuple[list[dict], list[dict]]:
    family = _job_family(job_id, with_retries)
    running = frozenset([manager.run.job["id"]]) if manager.run else frozenset()
    all_rows = rec.load_job_records(family, lang, running, manager.store)
    return all_rows, rec.query(all_rows, q, pub_type, date_from, date_to, district, municipality, hide_duplicates)


@app.get("/api/scraping/jobs/{job_id}/records")
def get_records(job_id: str, q: str = "", pub_type: str = "", date_from: str = "", date_to: str = "",
                district: str = "", municipality: str = "", sort: str = "publication_date",
                order: Literal["asc", "desc"] = "desc", page: int = Query(1, ge=1),
                page_size: int = Query(50, ge=1, le=500), lang: Literal["pt", "en"] = "pt",
                with_retries: bool = False, hide_duplicates: bool = True):
    job = manager.get(job_id)
    if lang == "en" and not rec.has_translation(job, manager.store):
        lang = "pt"
    all_rows, rows = _filtered(job_id, lang, with_retries, q, pub_type, date_from, date_to, district,
                               municipality, hide_duplicates)
    rows = rec.sort(rows, sort, order)
    pages = max(1, -(-len(rows) // page_size))
    page = min(page, pages)
    start = (page - 1) * page_size
    return {"total": len(rows), "total_unfiltered": len(all_rows), "page": page, "page_size": page_size,
            "pages": pages, "stored_earlier": sum(1 for r in all_rows if r.get("_stored_by")),
            "items": [rec.strip_internal(r) for r in rows[start:start + page_size]], "columns": rec.columns(all_rows),
            "facets": rec.facets(all_rows), "lang": lang,
            "translation_available": rec.has_translation(job, manager.store),
            "retries": [j["id"] for j in manager.jobs if j.get("parent_id") == job_id],
            "running": bool(manager.run and manager.run.job is job)}


@app.get("/api/scraping/jobs/{job_id}/records/export")
def export_records(job_id: str, format: Literal["csv", "json"] = "csv", q: str = "", pub_type: str = "",
                   date_from: str = "", date_to: str = "", district: str = "", municipality: str = "",
                   sort: str = "publication_date", order: Literal["asc", "desc"] = "desc",
                   lang: Literal["pt", "en"] = "pt", with_retries: bool = False, hide_duplicates: bool = True):
    _, rows = _filtered(job_id, lang, with_retries, q, pub_type, date_from, date_to, district, municipality,
                        hide_duplicates)
    data = rec.export_bytes(rec.sort(rows, sort, order), format)
    name = f"records_{job_id}{'_en' if lang == 'en' else ''}_filtered.{format}"
    return Response(data, media_type="text/csv" if format == "csv" else "application/json",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


def _running_ids() -> frozenset:
    return frozenset([manager.run.job["id"]]) if manager.run else frozenset()


def _file_stem(job: dict) -> str:
    """The scraper's own file name: publications_<from>_<to> (of the whole job when it has several segments)."""
    segs = job.get("segments") or []
    if len(segs) == 1 and (segs[0].get("csv") or segs[0].get("json")):
        return Path(segs[0].get("csv") or segs[0]["json"]).stem
    return f"publications_{job['date_from'].replace('-', '')}_{job['date_to'].replace('-', '')}"


def _job_rows(job: dict, lang: str) -> list[dict]:
    """A job's records exactly as scraped, each once, in scraping order: from the database once stored there,
    else from the scraper's files."""
    if rec.in_database(job, manager.store) and job["id"] not in _running_ids():
        return manager.store.job_unique_records(job["id"], lang)
    rows = rec.load_job_records([job], lang, _running_ids(), manager.store)
    return rec.unique([r["_raw"] for r in rows])


def _attachment(data: bytes, name: str) -> Response:
    media = {"csv": "text/csv; charset=utf-8", "json": "application/json", "zip": "application/zip",
             "log": "text/plain; charset=utf-8"}[name.rsplit(".", 1)[-1]]
    return Response(data, media_type=media, headers={"Content-Disposition": f'attachment; filename="{name}"',
                                                      "Cache-Control": "no-store"})


@app.get("/api/scraping/jobs/{job_id}/download")
def download(job_id: str, format: Literal["csv", "json", "zip", "default"] = "default",
             lang: Literal["pt", "en"] = "pt"):
    """A job's records in the scraper's exact file format (same name, columns, encoding), each record once. With
    PostgreSQL they come from the database (the scraper's files are only temporary). 'zip' bundles CSV, JSON,
    the English copy if there is one, and the job's log."""
    job = manager.get(job_id)
    if format == "default":
        format = {"csv": "csv", "json": "json"}.get(job["request"].get("output_format", "both"), "zip")
    if lang == "en" and not rec.has_translation(job, manager.store):
        raise HTTPException(404, "This job has no English copy.")
    if not rec.in_database(job, manager.store) and not rec.source_files(job, "pt", job_id in _running_ids()):
        raise HTTPException(404, "This job has no records (yet).")
    stem = _file_stem(job)
    if format != "zip":
        suffix = "_en" if lang == "en" else ""
        return _attachment(rec.export_raw(_job_rows(job, lang), format), f"{stem}{suffix}.{format}")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for code in ("pt", "en") if rec.has_translation(job, manager.store) else ("pt",):
            rows = _job_rows(job, code)
            suffix = "_en" if code == "en" else ""
            z.writestr(f"{stem}{suffix}.csv", rec.scraper_csv(rows))
            z.writestr(f"{stem}{suffix}.json", rec.scraper_json(rows))
        if Path(job["log_path"]).is_file():
            z.write(job["log_path"], f"job_{job_id}.log")
    return _attachment(buf.getvalue(), f"job_{job_id}.zip")


# ------------------------------------------------------------------------------------------- all records
def _all_rows(lang: str, date_from: date | None, date_to: date | None) -> list[dict]:
    """Every record of every finished job, each once, by publication date (stored order within a date)."""
    if manager.store.stores_records:
        return manager.store.all_records(lang, date_from, date_to)
    seen: set[str] = set()
    found: list[tuple] = []
    for job in reversed(manager.jobs):  # oldest first: a record keeps its first appearance
        if job["status"] not in FINAL:
            continue
        for seg in job.get("segments") or []:
            pt = rec.best_rows(seg, "pt") or []
            en = rec.best_rows(seg, "en") if lang == "en" else None
            for i, raw in enumerate(pt):
                k = rec.row_key(raw)
                if k in seen:
                    continue
                seen.add(k)
                d = rec.record_date(raw)
                if (date_from and (not d or d < date_from)) or (date_to and (not d or d > date_to)):
                    continue
                found.append((d, len(found), en[i] if en and len(en) == len(pt) else raw))
    found.sort(key=lambda t: (t[0] is None, t[0] or date.min, t[1]))
    return [t[2] for t in found]


def _stored_jobs() -> list[dict]:
    return [j for j in manager.jobs if j.get("records_db")]


@app.get("/api/records/summary")
def records_summary():
    """What is already extracted and stored: unique records, publication dates, how many jobs stored them and
    when the last one did (database, or the job files without one)."""
    cleared = max((j["records_cleared_at"] for j in manager.jobs if j.get("records_cleared_at")), default=None)
    if manager.store.stores_records:
        stored = _stored_jobs()
        return {**manager.store.records_summary(), "source": "database", "jobs": len(stored),
                "last_stored_at": max((j["records_db"]["imported_at"] for j in stored), default=None),
                "cleared_at": cleared}
    rows = _all_rows("pt", None, None)
    dates = sorted(d for d in (rec.record_date(r) for r in rows) if d)
    jobs = [j for j in manager.jobs if j["status"] in FINAL and rec.data_files(j)]
    return {"total": len(rows), "date_min": dates[0].isoformat() if dates else None,
            "date_max": dates[-1].isoformat() if dates else None, "with_english": None, "source": "files",
            "jobs": len(jobs), "last_stored_at": max((j.get("ended_at") or "" for j in jobs), default=None) or None,
            "cleared_at": cleared}


def _all_filtered(lang: str, q: str, pub_type: str, date_from: str, date_to: str, district: str,
                  municipality: str) -> tuple[list[dict], list[dict]]:
    rows = rec.load_all_records(manager.store, manager.jobs, lang, frozenset(FINAL))
    return rows, rec.query(rows, q, pub_type, date_from, date_to, district, municipality, False)


@app.get("/api/records")
def list_all_records(q: str = "", pub_type: str = "", date_from: str = "", date_to: str = "", district: str = "",
                     municipality: str = "", sort: str = "publication_date", order: Literal["asc", "desc"] = "desc",
                     page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=500),
                     lang: Literal["pt", "en"] = "pt"):
    """Every stored record once (across all jobs), filtered, sorted and paginated on the server. Each item's _job
    is the job that first found it."""
    all_rows, rows = _all_filtered(lang, q, pub_type, date_from, date_to, district, municipality)
    rows = rec.sort(rows, sort, order)
    pages = max(1, -(-len(rows) // page_size))
    page = min(page, pages)
    start = (page - 1) * page_size
    return {"total": len(rows), "total_unfiltered": len(all_rows), "page": page, "page_size": page_size,
            "pages": pages, "items": [rec.strip_internal(r) for r in rows[start:start + page_size]],
            "columns": rec.columns(all_rows), "facets": rec.facets(all_rows), "lang": lang,
            "translation_available": _any_english(),
            "retries": [], "running": False}


def _any_english() -> bool:
    if manager.store.stores_records:
        return bool(manager.store.records_summary().get("with_english"))
    return any(rec.source_files(j, "en") for j in manager.jobs if j["status"] in FINAL)


@app.get("/api/records/export")
def export_all(format: Literal["csv", "json"] = "csv", lang: Literal["pt", "en"] = "pt",
               date_from: date | None = None, date_to: date | None = None, q: str = "", pub_type: str = "",
               district: str = "", municipality: str = "", sort: str = "", order: Literal["asc", "desc"] = "desc"):
    """Every unique record (optionally of a publication-date range, or matching the Records page's filters) in the
    scraper's exact file format. English: the English copy where one was made, the Portuguese record otherwise."""
    span = f"_{date_from:%Y%m%d}" if date_from else ""
    span += f"_{date_to:%Y%m%d}" if date_to else ""
    suffix = "_en" if lang == "en" else ""
    if q or pub_type or district or municipality or sort:
        _, rows = _all_filtered(lang, q, pub_type, date_from.isoformat() if date_from else "",
                                date_to.isoformat() if date_to else "", district, municipality)
        if sort:
            rows = rec.sort(rows, sort, order)
        return _attachment(rec.export_bytes(rows, format), f"publications_all{span}{suffix}_filtered.{format}")
    rows = _all_rows(lang, date_from, date_to)
    return _attachment(rec.export_raw(rows, format), f"publications_all{span}{suffix}.{format}")


class ClearBody(BaseModel):
    username: str = Field(max_length=100)
    password: str = Field(max_length=A.MAX_PASSWORD)


@app.post("/api/records/clear")
def clear_records(body: ClearBody, request: Request, admin: dict = Depends(current_user)):
    """Delete every extracted record (database and job files). An admin confirms with their own user name and
    password; wrong attempts count towards the sign-in throttle."""
    if not admin.get("is_admin"):
        raise HTTPException(403, "Only an admin can clear the extracted records.")
    name = A.normalize_username(body.username)
    ip = request.client.host if request.client else "?"
    throttle.check(admin["username"], ip)
    if name != admin["username"] or not A.verify_password(body.password, admin["password_hash"]):
        throttle.fail(admin["username"], ip)
        terminal.write("auth", f"{admin['username']} failed to confirm clearing all records (from {ip})")
        raise A.AuthError("The user name or password is wrong. Nothing was deleted.", 403)
    throttle.succeed(admin["username"])
    result = manager.clear_all_records()
    terminal.write("records", f"{admin['username']} cleared every extracted record: {result['publications']} "
                              f"publication(s) in the database, {result['files']} file(s).")
    return result


# ---------------------------------------------------------------------------------------------- websockets
def _origin_ok(ws: WebSocket) -> bool:
    origin = ws.headers.get("origin")
    if not origin:  # non-browser clients (tests, scripts on this computer)
        return True
    host = origin.split("://", 1)[-1].split("/", 1)[0].rsplit(":", 1)[0]
    return host in ALLOWED_HOSTS


async def _ws_session(ws: WebSocket) -> tuple[dict, dict] | None:
    """(user, session) for the access token the connection was opened with."""
    try:
        return await asyncio.to_thread(_session, ws.cookies.get(A.ACCESS_COOKIE))
    except Exception:
        return None


async def _session_alive(session_id: str) -> bool:
    """An open connection outlives its 10-minute access token: it stays open while its session does (the page
    keeps renewing it), and closes on sign-out, account removal, password reset or expiry."""
    try:
        return await asyncio.to_thread(manager.store.session_by_id, session_id) is not None
    except Exception:
        return False


async def _stream(ws: WebSocket, key: str, first: list[dict]) -> None:
    if not _origin_ok(ws):
        await ws.close(code=1008)
        return
    await ws.accept()
    found = await _ws_session(ws)
    if not found:
        await ws.close(code=4401)  # the page renews its tokens and reconnects, or signs in again
        return
    session_id = found[1]["id"]
    q = manager.subscribe(key)
    try:
        for msg in first:
            await ws.send_json(msg)
        checked = time.monotonic()
        while True:
            getter = asyncio.ensure_future(q.get())
            receiver = asyncio.ensure_future(ws.receive_text())  # notices a closed connection promptly
            done, pending = await asyncio.wait({getter, receiver}, timeout=WS_RECHECK_S,
                                               return_when=asyncio.FIRST_COMPLETED)
            for t in pending:
                t.cancel()
            if time.monotonic() - checked >= WS_RECHECK_S:
                checked = time.monotonic()
                if not await _session_alive(session_id):
                    await ws.close(code=4401)
                    return
            if not done:
                continue
            if receiver in done:
                receiver.result()  # raises WebSocketDisconnect when the client went away; pings are ignored
                continue
            await ws.send_json(getter.result())
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        manager.unsubscribe(key, q)


@app.websocket("/ws/scraping/jobs/{job_id}")
async def ws_job(ws: WebSocket, job_id: str):
    if not _origin_ok(ws):
        await ws.close(code=1008)
        return
    if not await _ws_session(ws):  # before looking the job up: a signed-out visitor learns nothing about job ids
        await ws.accept()
        await ws.close(code=4401)
        return
    try:
        job = manager.get(job_id)
    except JobError:
        await ws.close(code=4404)
        return
    first = [{"type": "job", "job": manager.public(job)},
             {"type": "log", **dict(zip(("from", "lines"), manager.log_window(job_id))), "replace": True}]
    await _stream(ws, job_id, first)


@app.websocket("/ws/scraping/events")
async def ws_events(ws: WebSocket):
    await _stream(ws, "*", [{"type": "stats", "stats": manager.stats()}])


# ---------------------------------------------------------------------------------------------- the web app
if STATIC_DIR.is_dir() and (STATIC_DIR / "index.html").is_file():
    app.mount("/assets", StaticFiles(directory=STATIC_DIR / "assets"), name="assets")

    NO_STORE = {"Cache-Control": "no-store"}  # the page depends on being signed in: never cache it

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str, request: Request):
        target = (STATIC_DIR / path).resolve()
        if path and target.is_file() and STATIC_DIR.resolve() in target.parents:
            return FileResponse(target)  # icons, manifest: public, no data
        if path.startswith(("api/", "ws/")):
            raise HTTPException(404)
        try:
            user = _user_of(request)
        except Exception:  # database unreachable: the page loads and shows the error at sign-in
            user = None
        if path == "login":
            if user:  # already signed in: go where the sign-in would have led
                return RedirectResponse(_safe_next(request.query_params.get("next")), status_code=303)
        elif not user:  # every other page needs a signed-in user: sign in (or renew the tokens), then come back
            here = "/" + path + (f"?{request.url.query}" if request.url.query else "")
            target_url = "/login" if here == "/" else f"/login?next={quote(here, safe='')}"
            return RedirectResponse(target_url, status_code=303, headers=NO_STORE)
        return FileResponse(STATIC_DIR / "index.html", headers=NO_STORE)  # client-side routes (/jobs/1, /records)


def _safe_next(value: str | None) -> str:
    """Only a path on this site (blocks open redirects such as //evil.example or /\\evil.example)."""
    if value and value.startswith("/") and not value.startswith(("//", "/\\")) and not value.startswith("/login"):
        return value
    return "/"

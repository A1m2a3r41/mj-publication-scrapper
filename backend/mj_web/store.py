"""Where the dashboard keeps its state: jobs, settings, user accounts, sessions and (with PostgreSQL) the scraped
records.

  make_store()  -> PgStore (mj_web/pgstore.py) when DATABASE_URL is set, else JsonStore (local JSON files).

JsonStore writes its files atomically (a crash never leaves a half-written file). It keeps sessions in memory
(a restart signs everyone out) and does not copy records: they are read from the scraper's own CSV/JSON files.
"""
from __future__ import annotations

import json
import os
import tempfile
import threading
from pathlib import Path

from mj_ui.bridge import default_browser

from .auth import now_utc
from .paths import JOBS_FILE, SETTINGS_FILE, USERS_FILE

DEFAULT_SETTINGS = {
    "browser": default_browser(),
    "profile": "",
    "language": "en",
    "output_format": "both",
    "translate": False,
    "translate_content": False,
}


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)  # e.g. disk full: the previous file is untouched, no stray temp file
        raise


def read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


class DatabaseError(RuntimeError):
    """The database cannot be used (unreachable, wrong credentials, missing driver or permissions)."""


class JsonStore:
    kind = "files"
    stores_records = False

    def __init__(self, jobs_file: Path = JOBS_FILE, settings_file: Path = SETTINGS_FILE,
                 users_file: Path = USERS_FILE) -> None:
        self.jobs_file, self.settings_file, self.users_file = jobs_file, settings_file, users_file
        self.location = str(jobs_file.parent)
        self._lock = threading.Lock()
        self._sessions: dict[str, dict] = {}

    def close(self) -> None:
        pass

    def flush(self, timeout: float = 10.0) -> bool:
        return True

    # ------------------------------------------------------------------------------------------- jobs/settings
    def load_jobs(self) -> list[dict]:
        return read_json(self.jobs_file, [])

    def save_jobs(self, jobs: list[dict]) -> None:
        with self._lock:
            write_json(self.jobs_file, jobs)

    def delete_job(self, job_id: str) -> None:
        pass  # the job list is rewritten without it by save_jobs

    def load_settings(self) -> dict:
        return {**DEFAULT_SETTINGS, **read_json(self.settings_file, {})}

    def save_settings(self, settings: dict) -> None:
        with self._lock:
            write_json(self.settings_file, settings)

    # ------------------------------------------------------------------------------------------------ users
    def _users(self) -> list[dict]:
        return read_json(self.users_file, [])

    def count_users(self) -> int:
        return len(self._users())

    def list_users(self) -> list[dict]:
        return sorted(self._users(), key=lambda u: u["username"])

    def get_user(self, username: str) -> dict | None:
        return next((u for u in self._users() if u["username"] == username), None)

    def get_user_by_id(self, user_id: int) -> dict | None:
        return next((u for u in self._users() if u["id"] == user_id), None)

    def create_user(self, username: str, password_hash: str, is_admin: bool) -> dict:
        with self._lock:
            users = self._users()
            if any(u["username"] == username for u in users):
                raise KeyError(username)
            user = {"id": max((u["id"] for u in users), default=0) + 1, "username": username,
                    "password_hash": password_hash, "is_admin": bool(is_admin),
                    "created_at": now_utc().isoformat(timespec="seconds"), "last_login_at": None}
            write_json(self.users_file, users + [user])
            return user

    def update_user(self, user_id: int, *, password_hash: str | None = None, is_admin: bool | None = None,
                    last_login: bool = False) -> None:
        with self._lock:
            users = self._users()
            for u in users:
                if u["id"] == user_id:
                    if password_hash is not None:
                        u["password_hash"] = password_hash
                    if is_admin is not None:
                        u["is_admin"] = bool(is_admin)
                    if last_login:
                        u["last_login_at"] = now_utc().isoformat(timespec="seconds")
            write_json(self.users_file, users)

    def delete_user(self, user_id: int) -> None:
        with self._lock:
            write_json(self.users_file, [u for u in self._users() if u["id"] != user_id])
            self._sessions = {h: s for h, s in self._sessions.items() if s["user_id"] != user_id}

    # --------------------------------------------------------------------------------------------- sessions
    # In memory: a restart signs everyone out.
    def _with_user(self, session: dict | None) -> tuple[dict, dict] | None:
        if not session or session["expires_at"] <= now_utc():
            return None
        user = self.get_user_by_id(session["user_id"])
        return (user, dict(session)) if user else None

    def create_session(self, session: dict) -> None:
        now = now_utc()
        with self._lock:
            self._sessions = {k: v for k, v in self._sessions.items()
                              if v["refresh_expires"] > now and v["expires_at"] > now}
            self._sessions[session["id"]] = {**session, "prev_refresh_hash": None, "rotated_at": None,
                                             "created_at": now}

    def session_by_access(self, access_hash: str) -> tuple[dict, dict] | None:
        now = now_utc()
        s = next((v for v in list(self._sessions.values()) if v["access_hash"] == access_hash), None)
        return self._with_user(s) if s and s["access_expires"] > now else None

    def session_by_id(self, session_id: str) -> tuple[dict, dict] | None:
        s = self._sessions.get(session_id)
        return self._with_user(s) if s and s["refresh_expires"] > now_utc() else None

    def session_by_refresh(self, refresh_hash: str) -> tuple[dict, dict] | None:
        s = next((v for v in list(self._sessions.values())
                  if refresh_hash in (v["refresh_hash"], v["prev_refresh_hash"])), None)
        return self._with_user(s)

    def rotate_session(self, session_id: str, old_refresh_hash: str, tokens: dict) -> bool:
        now = now_utc()
        with self._lock:
            s = self._sessions.get(session_id)
            if (not s or s["refresh_hash"] != old_refresh_hash or s["refresh_expires"] <= now
                    or s["expires_at"] <= now):
                return False
            s.update(prev_refresh_hash=s["refresh_hash"], rotated_at=now,
                     **{k: tokens[k] for k in ("access_hash", "access_expires", "refresh_hash", "refresh_expires")})
            return True

    def delete_session(self, session_id: str) -> None:
        with self._lock:
            self._sessions.pop(session_id, None)

    def delete_user_sessions(self, user_id: int, except_id: str | None = None) -> None:
        with self._lock:
            self._sessions = {k: v for k, v in self._sessions.items() if v["user_id"] != user_id or k == except_id}

    # ---------------------------------------------------------------------------------------------- records
    # Without a database the scraper's files are the records: nothing is copied or deleted.
    def import_job_records(self, job: dict, parts) -> dict:
        return {"rows": 0, "new": 0, "already_stored": 0, "repeated": 0}

    def job_record_stats(self, job_id: str) -> dict:
        return {"rows": 0, "new": 0, "already_stored": 0, "repeated": 0}

    def load_records(self, job_id: str, lang: str) -> dict[int, list[dict]]:
        return {}

    def publications(self) -> list:
        return []

    def records_version(self) -> tuple:
        return ()

    def job_first_jobs(self, job_id: str) -> dict:
        return {}

    def clear_records(self) -> int:
        return 0

    def job_record_count(self, job_id: str) -> int:
        return 0

    def delete_orphan_records(self) -> int:
        return 0


def make_store():
    from .config import DATABASE_URL
    if DATABASE_URL:
        try:
            from .pgstore import PgStore
        except ImportError as e:
            raise DatabaseError(f"DATABASE_URL is set but the PostgreSQL driver is missing ({e}). "
                                "Install it: pip install -r requirements.txt") from e
        return PgStore(DATABASE_URL)
    return JsonStore()

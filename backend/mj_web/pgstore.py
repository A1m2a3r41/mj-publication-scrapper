"""PostgreSQL storage (used when DATABASE_URL is set).

Tables (in MJ_DB_SCHEMA, default public; created on first start):

  mj_meta       key/value: schema version, whether the local JSON files were imported
  mj_settings   one row: the Settings page (browser, profile, site language, output format, translation)
  mj_jobs       one row per job: the whole job as JSONB, plus id/status/dates as columns
  mj_publications  every scraped publication ONCE (unique on row_hash: the scraper's ten columns), with the
                record exactly as the scraper wrote it (json: key order and nulls kept), its English copy when one
                was made, and a few searchable columns
  mj_job_records   which publications each job found, in order (job, segment, row number -> publication)
  mj_users      sign-in accounts (scrypt password hashes)
  mj_auth_sessions  signed-in sessions: SHA-256 of the access and refresh tokens (never the tokens), expiries

Job state changes many times a second while a job runs. save_jobs() only takes a snapshot of the jobs that
changed and returns; a background thread writes it, so a slow or unreachable database never freezes the
dashboard. A failed write is retried (the newest snapshot wins) and shown in the server console.

The first time it starts with an empty database, it imports the job history, settings and accounts from the
local JSON files (ui_data/web/), which are left in place as a backup.
"""
from __future__ import annotations

import json
import sys
import threading
import time

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg.rows import dict_row
from psycopg.types.json import Json, Jsonb
from psycopg_pool import ConnectionPool, PoolTimeout

from .auth import now_utc
from .config import DB_SCHEMA, database_label
from .paths import JOBS_FILE, SETTINGS_FILE, USERS_FILE
from mj_ui.bridge import FIELDS

from .records import record_date, row_key
from .store import DEFAULT_SETTINGS, DatabaseError, read_json

SCHEMA_VERSION = "3"
RETRY_S = 5.0


def _ddl(s: str) -> list[str]:
    return [
        f'CREATE SCHEMA IF NOT EXISTS "{s}"',
        f'''CREATE TABLE IF NOT EXISTS "{s}".mj_meta (
              key   text PRIMARY KEY,
              value text NOT NULL)''',
        f'''CREATE TABLE IF NOT EXISTS "{s}".mj_settings (
              id         int PRIMARY KEY DEFAULT 1 CHECK (id = 1),
              data       jsonb NOT NULL,
              updated_at timestamptz NOT NULL DEFAULT now())''',
        f'''CREATE TABLE IF NOT EXISTS "{s}".mj_jobs (
              id         text PRIMARY KEY,
              parent_id  text,
              status     text NOT NULL,
              created_at timestamptz,
              data       jsonb NOT NULL,
              updated_at timestamptz NOT NULL DEFAULT now())''',
        f'CREATE INDEX IF NOT EXISTS mj_jobs_created_idx ON "{s}".mj_jobs (created_at DESC)',
        f'''CREATE TABLE IF NOT EXISTS "{s}".mj_publications (
              id               bigserial PRIMARY KEY,
              row_hash         text NOT NULL UNIQUE,
              publication_date date,
              nif_nipc         text,
              entity_name      text,
              publication_type text,
              data             json NOT NULL,
              data_en          json,
              first_job_id     text,
              created_at       timestamptz NOT NULL DEFAULT now())''',
        f'CREATE INDEX IF NOT EXISTS mj_publications_date_idx ON "{s}".mj_publications (publication_date)',
        f'CREATE INDEX IF NOT EXISTS mj_publications_nif_idx ON "{s}".mj_publications (nif_nipc)',
        f'''CREATE TABLE IF NOT EXISTS "{s}".mj_job_records (
              job_id         text NOT NULL REFERENCES "{s}".mj_jobs (id) ON DELETE CASCADE,
              segment        int  NOT NULL,
              row_no         int  NOT NULL,
              publication_id bigint NOT NULL REFERENCES "{s}".mj_publications (id) ON DELETE CASCADE,
              PRIMARY KEY (job_id, segment, row_no))''',
        f'CREATE INDEX IF NOT EXISTS mj_job_records_pub_idx ON "{s}".mj_job_records (publication_id)',
        f'''CREATE TABLE IF NOT EXISTS "{s}".mj_users (
              id            bigserial PRIMARY KEY,
              username      text NOT NULL UNIQUE,
              password_hash text NOT NULL,
              is_admin      boolean NOT NULL DEFAULT false,
              created_at    timestamptz NOT NULL DEFAULT now(),
              last_login_at timestamptz)''',
        f'DROP TABLE IF EXISTS "{s}".mj_sessions',  # version 2: one cookie token per session
        f'''CREATE TABLE IF NOT EXISTS "{s}".mj_auth_sessions (
              id                text PRIMARY KEY,
              user_id           bigint NOT NULL REFERENCES "{s}".mj_users (id) ON DELETE CASCADE,
              access_hash       text NOT NULL UNIQUE,
              access_expires    timestamptz NOT NULL,
              refresh_hash      text NOT NULL UNIQUE,
              refresh_expires   timestamptz NOT NULL,
              prev_refresh_hash text,
              rotated_at        timestamptz,
              created_at        timestamptz NOT NULL DEFAULT now(),
              expires_at        timestamptz NOT NULL)''',
        f'CREATE INDEX IF NOT EXISTS mj_auth_sessions_user_idx ON "{s}".mj_auth_sessions (user_id)',
        f'CREATE INDEX IF NOT EXISTS mj_auth_sessions_prev_idx ON "{s}".mj_auth_sessions (prev_refresh_hash)',
    ]


def _dumps(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str)


def _reason(e: Exception) -> str:
    text = str(e).strip()
    return text.splitlines()[-1] if text else type(e).__name__


def create_database(url: str) -> None:
    """CREATE DATABASE for the database named in `url`, connecting to the same server's maintenance database
    ('postgres', else 'template1') with the same credentials. Raises DatabaseError (with the SQL an admin can
    run instead) when the user may not create databases."""
    params = conninfo_to_dict(url)
    name = params.get("dbname") or ""
    label = database_label(url)
    if not name:
        raise DatabaseError("DATABASE_URL names no database.")
    last: Exception | None = None
    for maintenance in ("postgres", "template1"):
        try:
            with psycopg.connect(make_conninfo(**{**params, "dbname": maintenance}), connect_timeout=10,
                                 autocommit=True) as c:  # CREATE DATABASE cannot run inside a transaction
                c.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
            print(f"Created the database {label}.")
            break
        except psycopg.errors.DuplicateDatabase:
            break  # created meanwhile (another start): fine
        except psycopg.errors.InsufficientPrivilege as e:
            user = params.get("user") or "the configured user"
            raise DatabaseError(
                f"The database {label} does not exist, and the user {user!r} is not allowed to create databases.\n"
                f"Ask a PostgreSQL admin to run ONE of:\n"
                f'    CREATE DATABASE "{name}" OWNER {user};\n'
                f"    ALTER ROLE {user} CREATEDB;      (then start the dashboard again: it creates the database)") from e
        except psycopg.OperationalError as e:  # this maintenance database is not reachable: try the next one
            last = e
    else:
        raise DatabaseError(f"The database {label} does not exist and could not be created: {_reason(last)}")
    try:
        psycopg.connect(url, connect_timeout=10).close()
    except psycopg.Error as e:
        raise DatabaseError(f"Cannot connect to the new database {label}: {_reason(e)}") from e


def _pub_params(raw: dict, raw_en: dict | None, job_id: str) -> tuple:
    return (row_key(raw), record_date(raw), raw.get("nif_nipc"), raw.get("entity_name"), raw.get("publication_type"),
            Json(raw), Json(raw_en) if raw_en is not None else None, job_id)


class PgStore:
    kind = "postgres"
    stores_records = True

    def __init__(self, url: str, schema: str = DB_SCHEMA, migrate_files: bool = True) -> None:
        self.location = database_label(url)
        self.s = schema
        try:  # one plain connection first: a wrong URL fails at once, with the server's own reason
            psycopg.connect(url, connect_timeout=10).close()
        except psycopg.Error as e:
            if "does not exist" in str(e) and "database" in str(e):
                create_database(url)  # missing database: create it (needs the CREATEDB right)
            else:
                raise DatabaseError(f"Cannot connect to the database {self.location}: {_reason(e)}") from e
        self.pool = ConnectionPool(url, min_size=1, max_size=6, timeout=15, open=False,
                                   check=ConnectionPool.check_connection,
                                   kwargs={"connect_timeout": 10, "application_name": "mj-dashboard"})
        try:
            self.pool.open(wait=True, timeout=20)
        except PoolTimeout as e:
            self.pool.close()
            raise DatabaseError(f"Cannot open connections to the database {self.location}.") from e
        try:
            self._create_schema()
            if migrate_files:
                self._import_local_files()
        except psycopg.Error as e:
            self.pool.close()
            raise DatabaseError(f"The database {self.location} cannot be set up: {_reason(e)}") from e
        self._written: dict[str, str] = {}      # job id -> JSON last written (only changes are sent)
        self._pending: dict[str, tuple] = {}    # job id -> newest unsaved snapshot
        self._deleted: set[str] = set()
        self._cv = threading.Condition()
        self._db_lock = threading.Lock()
        self._busy = False
        self._closing = False
        self._last_error = ""
        self._writer = threading.Thread(target=self._write_loop, name="mj-db-writer", daemon=True)
        self._writer.start()

    def _t(self, name: str) -> str:
        return f'"{self.s}".{name}'

    def _create_schema(self) -> None:
        with self.pool.connection() as c:
            for stmt in _ddl(self.s):
                c.execute(stmt)
            self._migrate_v1_records(c)
            c.execute(f"INSERT INTO {self._t('mj_meta')} (key, value) VALUES ('schema_version', %s) "
                      "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value", (SCHEMA_VERSION,))

    def _migrate_v1_records(self, c) -> None:
        """Version 1 kept one copy of every record per job (mj_records). Move them to the unique tables, then
        drop the old table."""
        if not c.execute("SELECT to_regclass(%s)", (f'"{self.s}".mj_records',)).fetchone()[0]:
            return
        rows = c.execute(f"SELECT job_id, segment, lang, row_no, data FROM {self._t('mj_records')} "
                         "ORDER BY job_id, segment, row_no, lang").fetchall()
        pt = {(j, sg, r): d for j, sg, lang, r, d in rows if lang == "pt"}
        en = {(j, sg, r): d for j, sg, lang, r, d in rows if lang == "en"}
        with c.transaction():
            for (job_id, segment, row_no), data in pt.items():
                raw = {**{f: data.get(f) for f in FIELDS}, **{k: v for k, v in data.items() if k not in FIELDS}}
                raw_en = en.get((job_id, segment, row_no))
                if raw_en is not None:
                    raw_en = {**{f: raw_en.get(f) for f in FIELDS}, **{k: v for k, v in raw_en.items() if k not in FIELDS}}
                pub_id = self._upsert_publication(c, raw, raw_en, job_id)[0]
                c.execute(f"INSERT INTO {self._t('mj_job_records')} (job_id, segment, row_no, publication_id) "
                          "VALUES (%s, %s, %s, %s) ON CONFLICT DO NOTHING", (job_id, segment, row_no, pub_id))
            c.execute(f"DROP TABLE {self._t('mj_records')}")
        if rows:
            print(f"Database: moved {len(pt)} record(s) to the unique publications table.")

    def _import_local_files(self) -> None:
        """One time only: bring the job history, settings and accounts kept so far in JSON files into the
        database. The scraped records follow when the job manager starts (they are read from the job files)."""
        with self.pool.connection() as c:
            if c.execute(f"SELECT 1 FROM {self._t('mj_meta')} WHERE key = 'imported_local_files'").fetchone():
                return
            jobs = read_json(JOBS_FILE, [])
            settings = read_json(SETTINGS_FILE, None)
            users = read_json(USERS_FILE, [])
            with c.transaction():
                for j in jobs:
                    self._upsert_job(c, j["id"], _dumps(j), j.get("created_at"), j.get("status", ""),
                                     j.get("parent_id"))
                if settings and not c.execute(f"SELECT 1 FROM {self._t('mj_settings')}").fetchone():
                    c.execute(f"INSERT INTO {self._t('mj_settings')} (id, data) VALUES (1, %s)",
                              (Jsonb({**DEFAULT_SETTINGS, **settings}),))
                for u in users:
                    c.execute(f"INSERT INTO {self._t('mj_users')} (username, password_hash, is_admin) "
                              "VALUES (%s, %s, %s) ON CONFLICT (username) DO NOTHING",
                              (u["username"], u["password_hash"], bool(u.get("is_admin"))))
                c.execute(f"INSERT INTO {self._t('mj_meta')} (key, value) VALUES ('imported_local_files', %s)",
                          (now_utc().isoformat(timespec="seconds"),))
            if jobs or settings or users:
                print(f"Imported {len(jobs)} job(s), {'the settings, ' if settings else ''}{len(users)} account(s) "
                      f"from {JOBS_FILE.parent} into the database. The JSON files are kept as a backup.")

    def close(self) -> None:
        self.flush()
        with self._cv:
            self._closing = True
            self._cv.notify_all()
        self._writer.join(timeout=5)
        self.pool.close()

    # ------------------------------------------------------------------------------------------------- jobs
    def load_jobs(self) -> list[dict]:
        with self.pool.connection() as c:
            rows = c.execute(f"SELECT data FROM {self._t('mj_jobs')} ORDER BY created_at DESC NULLS LAST, id DESC"
                             ).fetchall()
        jobs = [r[0] for r in rows]
        self._written = {j["id"]: _dumps(j) for j in jobs}
        return jobs

    def save_jobs(self, jobs: list[dict]) -> None:
        changed = {}
        for j in jobs:
            s = _dumps(j)
            if self._written.get(j["id"]) != s:
                changed[j["id"]] = (s, j.get("created_at"), j.get("status", ""), j.get("parent_id"))
        if changed:
            with self._cv:
                self._pending.update(changed)
                self._cv.notify()

    def delete_job(self, job_id: str) -> None:
        with self._cv:
            self._pending.pop(job_id, None)
            self._deleted.add(job_id)
        with self._db_lock, self.pool.connection() as c:
            c.execute(f"DELETE FROM {self._t('mj_jobs')} WHERE id = %s", (job_id,))  # records cascade
        self._written.pop(job_id, None)

    def flush(self, timeout: float = 10.0) -> bool:
        """Wait until every job snapshot handed over so far is written (or the timeout passes)."""
        end = time.monotonic() + timeout
        with self._cv:
            while (self._pending or self._busy) and time.monotonic() < end:
                self._cv.wait(0.1)
            return not (self._pending or self._busy)

    def _upsert_job(self, c, job_id: str, data: str, created_at, status: str, parent_id) -> None:
        c.execute(f"INSERT INTO {self._t('mj_jobs')} (id, parent_id, status, created_at, data, updated_at) "
                  "VALUES (%s, %s, %s, %s::timestamptz, %s::jsonb, now()) "
                  "ON CONFLICT (id) DO UPDATE SET parent_id = EXCLUDED.parent_id, status = EXCLUDED.status, "
                  "created_at = EXCLUDED.created_at, data = EXCLUDED.data, updated_at = now()",
                  (job_id, parent_id, status, created_at, data))

    def _write_loop(self) -> None:
        while True:
            with self._cv:
                while not self._pending and not self._closing:
                    self._cv.wait()
                if self._closing and not self._pending:
                    return
                batch, self._pending = self._pending, {}
                self._busy = True
            try:
                with self._db_lock, self.pool.connection() as c, c.transaction():
                    for job_id, (data, created_at, status, parent_id) in batch.items():
                        if job_id not in self._deleted:
                            self._upsert_job(c, job_id, data, created_at, status, parent_id)
                for job_id, (data, *_rest) in batch.items():
                    self._written[job_id] = data
                if self._last_error:
                    print("Database: job history is being saved again.", file=sys.stderr)
                    self._last_error = ""
            except Exception as e:  # keep the snapshot (unless a newer one arrived) and try again
                msg = f"{type(e).__name__}: {str(e).strip().splitlines()[0] if str(e).strip() else ''}"
                if msg != self._last_error:
                    print(f"Database: could not save the job history ({msg}); retrying every {RETRY_S:.0f} s.",
                          file=sys.stderr)
                    self._last_error = msg
                with self._cv:
                    for k, v in batch.items():
                        self._pending.setdefault(k, v)
                    self._busy = False
                    self._cv.notify_all()
                    if self._closing:
                        return
                    self._cv.wait(RETRY_S)
                continue
            with self._cv:
                self._busy = False
                self._cv.notify_all()

    # --------------------------------------------------------------------------------------------- settings
    def load_settings(self) -> dict:
        with self.pool.connection() as c:
            row = c.execute(f"SELECT data FROM {self._t('mj_settings')} WHERE id = 1").fetchone()
        return {**DEFAULT_SETTINGS, **(row[0] if row else {})}

    def save_settings(self, settings: dict) -> None:
        with self.pool.connection() as c:
            c.execute(f"INSERT INTO {self._t('mj_settings')} (id, data, updated_at) VALUES (1, %s, now()) "
                      "ON CONFLICT (id) DO UPDATE SET data = EXCLUDED.data, updated_at = now()", (Jsonb(settings),))

    # ------------------------------------------------------------------------------------------------ users
    _USER_COLS = "id, username, password_hash, is_admin, created_at, last_login_at"

    def count_users(self) -> int:
        with self.pool.connection() as c:
            return c.execute(f"SELECT count(*) FROM {self._t('mj_users')}").fetchone()[0]

    def list_users(self) -> list[dict]:
        with self.pool.connection() as c, c.cursor(row_factory=dict_row) as cur:
            return cur.execute(f"SELECT {self._USER_COLS} FROM {self._t('mj_users')} ORDER BY username").fetchall()

    def get_user(self, username: str) -> dict | None:
        with self.pool.connection() as c, c.cursor(row_factory=dict_row) as cur:
            return cur.execute(f"SELECT {self._USER_COLS} FROM {self._t('mj_users')} WHERE username = %s",
                               (username,)).fetchone()

    def get_user_by_id(self, user_id: int) -> dict | None:
        with self.pool.connection() as c, c.cursor(row_factory=dict_row) as cur:
            return cur.execute(f"SELECT {self._USER_COLS} FROM {self._t('mj_users')} WHERE id = %s",
                               (user_id,)).fetchone()

    def create_user(self, username: str, password_hash: str, is_admin: bool) -> dict:
        try:
            with self.pool.connection() as c, c.cursor(row_factory=dict_row) as cur:
                return cur.execute(f"INSERT INTO {self._t('mj_users')} (username, password_hash, is_admin) "
                                   f"VALUES (%s, %s, %s) RETURNING {self._USER_COLS}",
                                   (username, password_hash, bool(is_admin))).fetchone()
        except psycopg.errors.UniqueViolation as e:
            raise KeyError(username) from e

    def update_user(self, user_id: int, *, password_hash: str | None = None, is_admin: bool | None = None,
                    last_login: bool = False) -> None:
        sets, args = [], []
        if password_hash is not None:
            sets.append("password_hash = %s")
            args.append(password_hash)
        if is_admin is not None:
            sets.append("is_admin = %s")
            args.append(bool(is_admin))
        if last_login:
            sets.append("last_login_at = now()")
        if sets:
            with self.pool.connection() as c:
                c.execute(f"UPDATE {self._t('mj_users')} SET {', '.join(sets)} WHERE id = %s", (*args, user_id))

    def delete_user(self, user_id: int) -> None:
        with self.pool.connection() as c:
            c.execute(f"DELETE FROM {self._t('mj_users')} WHERE id = %s", (user_id,))  # sessions cascade

    # --------------------------------------------------------------------------------------------- sessions
    _SESSION_COLS = ("s.id, s.user_id, s.access_hash, s.access_expires, s.refresh_hash, s.refresh_expires, "
                     "s.prev_refresh_hash, s.rotated_at, s.created_at, s.expires_at, "
                     "u.username, u.password_hash, u.is_admin, u.created_at AS user_created_at, u.last_login_at")

    def _session_row(self, where: str, args: tuple) -> tuple[dict, dict] | None:
        with self.pool.connection() as c, c.cursor(row_factory=dict_row) as cur:
            row = cur.execute(
                f"SELECT {self._SESSION_COLS} FROM {self._t('mj_auth_sessions')} s "
                f"JOIN {self._t('mj_users')} u ON u.id = s.user_id WHERE {where}", args).fetchone()
        if not row:
            return None
        user = {"id": row["user_id"], "username": row.pop("username"), "password_hash": row.pop("password_hash"),
                "is_admin": row.pop("is_admin"), "created_at": row.pop("user_created_at"),
                "last_login_at": row.pop("last_login_at")}
        return user, row

    def create_session(self, session: dict) -> None:
        with self.pool.connection() as c:
            c.execute(f"DELETE FROM {self._t('mj_auth_sessions')} WHERE refresh_expires < now() OR expires_at < now()")
            c.execute(f"INSERT INTO {self._t('mj_auth_sessions')} (id, user_id, access_hash, access_expires, "
                      "refresh_hash, refresh_expires, expires_at) VALUES (%s, %s, %s, %s, %s, %s, %s)",
                      (session["id"], session["user_id"], session["access_hash"], session["access_expires"],
                       session["refresh_hash"], session["refresh_expires"], session["expires_at"]))

    def session_by_access(self, access_hash: str) -> tuple[dict, dict] | None:
        return self._session_row("s.access_hash = %s AND s.access_expires > now() AND s.expires_at > now()",
                                 (access_hash,))

    def session_by_id(self, session_id: str) -> tuple[dict, dict] | None:
        return self._session_row("s.id = %s AND s.refresh_expires > now() AND s.expires_at > now()", (session_id,))

    def session_by_refresh(self, refresh_hash: str) -> tuple[dict, dict] | None:
        """The session whose current or just-replaced refresh token this is (the caller tells which)."""
        return self._session_row("(s.refresh_hash = %s OR s.prev_refresh_hash = %s) AND s.expires_at > now()",
                                 (refresh_hash, refresh_hash))

    def rotate_session(self, session_id: str, old_refresh_hash: str, tokens: dict) -> bool:
        """Replace the session's tokens, only if old_refresh_hash is still its current refresh token (of two
        renewals at the same moment, one wins)."""
        with self.pool.connection() as c:
            cur = c.execute(
                f"UPDATE {self._t('mj_auth_sessions')} SET access_hash = %s, access_expires = %s, refresh_hash = %s, "
                "refresh_expires = %s, prev_refresh_hash = refresh_hash, rotated_at = now() "
                "WHERE id = %s AND refresh_hash = %s AND refresh_expires > now() AND expires_at > now()",
                (tokens["access_hash"], tokens["access_expires"], tokens["refresh_hash"], tokens["refresh_expires"],
                 session_id, old_refresh_hash))
            return cur.rowcount == 1

    def delete_session(self, session_id: str) -> None:
        with self.pool.connection() as c:
            c.execute(f"DELETE FROM {self._t('mj_auth_sessions')} WHERE id = %s", (session_id,))

    def delete_user_sessions(self, user_id: int, except_id: str | None = None) -> None:
        with self.pool.connection() as c:
            c.execute(f"DELETE FROM {self._t('mj_auth_sessions')} WHERE user_id = %s AND id <> %s",
                      (user_id, except_id or ""))

    # ---------------------------------------------------------------------------------------------- records
    def _upsert_publication(self, c, raw: dict, raw_en: dict | None, job_id: str) -> int:
        """The id of the publication with this record's fingerprint, inserting it if new. An existing record is
        never changed, except that an English copy is added (or refreshed) when one comes with it."""
        return c.execute(
            f"INSERT INTO {self._t('mj_publications')} (row_hash, publication_date, nif_nipc, entity_name, "
            "publication_type, data, data_en, first_job_id) VALUES (%s, %s, %s, %s, %s, %s, %s, %s) "
            "ON CONFLICT (row_hash) DO UPDATE SET data_en = COALESCE(EXCLUDED.data_en, "
            f"{self._t('mj_publications')}.data_en) RETURNING id, (xmax = 0)",
            _pub_params(raw, raw_en, job_id)).fetchone()

    def import_job_records(self, job: dict, parts: list[tuple[int, list[dict], list[dict] | None]]) -> dict:
        """Store a finished job's records in one transaction: each publication once (new ones are added, known
        ones are reused), and the job's own list of what it found, in order. Returns the counts."""
        rows = new = 0
        with self._db_lock, self.pool.connection() as c, c.transaction():
            self._upsert_job(c, job["id"], _dumps(job), job.get("created_at"), job.get("status", ""),
                             job.get("parent_id"))
            c.execute(f"DELETE FROM {self._t('mj_job_records')} WHERE job_id = %s", (job["id"],))
            with c.cursor() as cur:
                for segment, raws, raws_en in parts:
                    if not raws:
                        continue
                    params = [_pub_params(r, raws_en[i] if raws_en else None, job["id"]) for i, r in enumerate(raws)]
                    cur.executemany(
                        f"INSERT INTO {self._t('mj_publications')} (row_hash, publication_date, nif_nipc, "
                        "entity_name, publication_type, data, data_en, first_job_id) "
                        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) "
                        "ON CONFLICT (row_hash) DO UPDATE SET data_en = COALESCE(EXCLUDED.data_en, "
                        f"{self._t('mj_publications')}.data_en) RETURNING id, (xmax = 0)", params, returning=True)
                    ids = []
                    while True:
                        pub_id, inserted = cur.fetchone()
                        ids.append(pub_id)
                        new += bool(inserted)
                        if not cur.nextset():
                            break
                    cur.executemany(
                        f"INSERT INTO {self._t('mj_job_records')} (job_id, segment, row_no, publication_id) "
                        "VALUES (%s, %s, %s, %s)", [(job["id"], segment, i, pid) for i, pid in enumerate(ids)])
                    rows += len(ids)
            stored = c.execute(f"SELECT count(*) FROM {self._t('mj_job_records')} WHERE job_id = %s",
                               (job["id"],)).fetchone()[0]
            if stored != rows:  # never report success (and let the files be removed) unless every row is in
                raise DatabaseError(f"Stored {stored} of {rows} record(s) of job {job['id']}.")
        self._written[job["id"]] = _dumps(job)
        return self.job_record_stats(job["id"])

    def job_record_stats(self, job_id: str) -> dict:
        """How a job's records split: rows it found; distinct publications; of those, new (first found by this
        job) and already stored (first found by an earlier job); and rows that repeat a publication of the same
        job (the site lists some publications on several result pages)."""
        with self.pool.connection() as c:
            rows, distinct, new = c.execute(
                f"SELECT count(*), count(DISTINCT r.publication_id), "
                f"count(DISTINCT r.publication_id) FILTER (WHERE p.first_job_id = %s) "
                f"FROM {self._t('mj_job_records')} r JOIN {self._t('mj_publications')} p ON p.id = r.publication_id "
                "WHERE r.job_id = %s", (job_id, job_id)).fetchone()
        return {"rows": rows, "new": new, "already_stored": distinct - new, "repeated": rows - distinct}

    def load_records(self, job_id: str, lang: str) -> dict[int, list[dict]]:
        """A job's records exactly as scraped, per segment and in order (English: None where no copy exists)."""
        col = "p.data_en" if lang == "en" else "p.data"
        out: dict[int, list[dict]] = {}
        with self.pool.connection() as c:
            for segment, data in c.execute(
                    f"SELECT r.segment, {col} FROM {self._t('mj_job_records')} r "
                    f"JOIN {self._t('mj_publications')} p ON p.id = r.publication_id "
                    "WHERE r.job_id = %s ORDER BY r.segment, r.row_no", (job_id,)):
                out.setdefault(segment, []).append(data)
        return out

    def job_record_count(self, job_id: str) -> int:
        with self.pool.connection() as c:
            return c.execute(f"SELECT count(*) FROM {self._t('mj_job_records')} WHERE job_id = %s",
                             (job_id,)).fetchone()[0]

    def job_unique_records(self, job_id: str, lang: str = "pt") -> list[dict]:
        """A job's records, each publication once, in the order the job found them."""
        col = "COALESCE(p.data_en, p.data)" if lang == "en" else "p.data"
        with self.pool.connection() as c:
            return [r[0] for r in c.execute(
                f"SELECT {col} FROM (SELECT publication_id, min(segment * 1000000 + row_no) AS pos "
                f"FROM {self._t('mj_job_records')} WHERE job_id = %s GROUP BY publication_id) j "
                f"JOIN {self._t('mj_publications')} p ON p.id = j.publication_id ORDER BY j.pos", (job_id,))]

    def all_records(self, lang: str = "pt", date_from=None, date_to=None) -> list[dict]:
        """Every stored publication once, oldest publication date first (in the order they were stored)."""
        col = "COALESCE(data_en, data)" if lang == "en" else "data"
        where, args = [], []
        if date_from:
            where.append("publication_date >= %s")
            args.append(date_from)
        if date_to:
            where.append("publication_date <= %s")
            args.append(date_to)
        sql_where = f"WHERE {' AND '.join(where)}" if where else ""
        with self.pool.connection() as c:
            return [r[0] for r in c.execute(
                f"SELECT {col} FROM {self._t('mj_publications')} {sql_where} "
                "ORDER BY publication_date NULLS LAST, id", args)]

    def records_summary(self) -> dict:
        with self.pool.connection() as c:
            total, dmin, dmax, en = c.execute(
                f"SELECT count(*), min(publication_date), max(publication_date), count(data_en) "
                f"FROM {self._t('mj_publications')}").fetchone()
        return {"total": total, "date_min": dmin.isoformat() if dmin else None,
                "date_max": dmax.isoformat() if dmax else None, "with_english": en}

    def publications(self) -> list[tuple[dict, dict | None, str | None]]:
        """Every stored publication once: (record, English copy or None, job that first found it), by publication
        date, then in the order they were stored."""
        with self.pool.connection() as c:
            return list(c.execute(f"SELECT data, data_en, first_job_id FROM {self._t('mj_publications')} "
                                  "ORDER BY publication_date NULLS LAST, id"))

    def records_version(self) -> tuple:
        """Changes whenever publications are added, removed or get an English copy (for caches)."""
        with self.pool.connection() as c:
            return tuple(c.execute(f"SELECT count(*), coalesce(max(id), 0), count(data_en) "
                                   f"FROM {self._t('mj_publications')}").fetchone())

    def job_first_jobs(self, job_id: str) -> dict[int, list[str | None]]:
        """For each of a job's records (same order as load_records): the job that first stored that publication."""
        out: dict[int, list[str | None]] = {}
        with self.pool.connection() as c:
            for segment, first in c.execute(
                    f"SELECT r.segment, p.first_job_id FROM {self._t('mj_job_records')} r "
                    f"JOIN {self._t('mj_publications')} p ON p.id = r.publication_id "
                    "WHERE r.job_id = %s ORDER BY r.segment, r.row_no", (job_id,)):
                out.setdefault(segment, []).append(first)
        return out

    def clear_records(self) -> int:
        """Delete every stored publication and every job's list of them. Returns how many publications there were."""
        with self.pool.connection() as c, c.transaction():
            n = c.execute(f"SELECT count(*) FROM {self._t('mj_publications')}").fetchone()[0]
            c.execute(f"DELETE FROM {self._t('mj_job_records')}")
            c.execute(f"DELETE FROM {self._t('mj_publications')}")
        return n

    def delete_orphan_records(self) -> int:
        """Remove publications that no job refers to any more (after a job was deleted with its data)."""
        with self.pool.connection() as c:
            return c.execute(f"DELETE FROM {self._t('mj_publications')} p WHERE NOT EXISTS (SELECT 1 FROM "
                             f"{self._t('mj_job_records')} r WHERE r.publication_id = p.id)").rowcount

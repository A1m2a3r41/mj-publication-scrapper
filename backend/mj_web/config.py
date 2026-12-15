"""Configuration from the environment, with a `.env` file in the project folder as a fallback.

  DATABASE_URL      postgresql://user:password@host:5432/dbname. When set, jobs, settings, scraped records, user
                    accounts and sessions are kept in PostgreSQL. When empty, they are kept in local JSON files
                    under ui_data/web/ (the scraper's CSV/JSON output files are written in both cases).
  MJ_DB_SCHEMA      PostgreSQL schema for the dashboard's tables (default: public). Created if missing.
  MJ_ACCESS_MINUTES   life of an access token (default: 10); the page renews it before it ends.
  MJ_REFRESH_MINUTES  life of a refresh token (default: 30); each renewal issues a new one, so a sign-in ends
                      this long after the dashboard was last open.
  MJ_SESSION_HOURS    longest a sign-in lasts, however active (default: 12).

A variable already set in the environment wins over the same name in `.env`.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from urllib.parse import urlsplit

from mj_ui.bridge import PROJECT_DIR

ENV_FILE = Path(os.environ.get("MJ_ENV_FILE", PROJECT_DIR / ".env"))


def _load_env_file(path: Path) -> None:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError:
        return
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip().removeprefix("export ").strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key) and key not in os.environ:
            os.environ[key] = value


_load_env_file(ENV_FILE)

DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
DB_SCHEMA = os.environ.get("MJ_DB_SCHEMA", "public").strip() or "public"
SESSION_HOURS = max(float(os.environ.get("MJ_SESSION_HOURS", "12") or 12), 0.25)
ACCESS_MINUTES = min(max(float(os.environ.get("MJ_ACCESS_MINUTES", "10") or 10), 1.0), 60.0)
REFRESH_MINUTES = max(float(os.environ.get("MJ_REFRESH_MINUTES", "30") or 30), ACCESS_MINUTES + 1)

if not re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", DB_SCHEMA):
    raise SystemExit(f"MJ_DB_SCHEMA must be a lower-case identifier (letters, digits, _), not {DB_SCHEMA!r}.")


def database_label(url: str = DATABASE_URL) -> str:
    """host:port/dbname, never the user name or password (safe to show and log)."""
    if not url:
        return ""
    u = urlsplit(url)
    return f"{u.hostname or 'localhost'}:{u.port or 5432}{u.path or ''}"

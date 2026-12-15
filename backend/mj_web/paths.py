"""Where the web dashboard keeps its files. Everything is under the project folder, next to the CLI's own output."""
from __future__ import annotations

import os
from pathlib import Path

from mj_ui.bridge import PROJECT_DIR, SCRAPER, TRANSLATOR  # noqa: F401  (re-exported)

CHILD_RUNNER = PROJECT_DIR / "mj_ui" / "child_runner.py"
DATA_DIR = Path(os.environ.get("MJ_WEB_DATA", PROJECT_DIR / "ui_data" / "web"))
JOBS_FILE = DATA_DIR / "jobs.json"
SETTINGS_FILE = DATA_DIR / "settings.json"
USERS_FILE = DATA_DIR / "users.json"   # only without a database (DATABASE_URL); holds password hashes only
LOG_DIR = DATA_DIR / "logs"
RUN_DIR = DATA_DIR / "run"            # stop / pause files and the active-job lock
OUTPUT_ROOT = Path(os.environ.get("MJ_WEB_OUTPUT", PROJECT_DIR / "output" / "jobs"))  # one folder per job
STATIC_DIR = Path(__file__).resolve().parent / "static"  # the built React app (frontend/ -> npm run build)


def ensure_dirs() -> None:
    for d in (DATA_DIR, LOG_DIR, RUN_DIR, OUTPUT_ROOT):
        d.mkdir(parents=True, exist_ok=True)

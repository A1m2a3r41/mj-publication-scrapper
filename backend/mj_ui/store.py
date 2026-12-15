"""Local settings and job history (plain JSON files under ./ui_data; packaged app: %LOCALAPPDATA%\\<app name>)."""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from .bridge import APP_NAME, FROZEN, PROJECT_DIR, default_browser

if FROZEN and os.environ.get("LOCALAPPDATA"):
    DATA_DIR = Path(os.environ["LOCALAPPDATA"]) / APP_NAME
else:
    DATA_DIR = PROJECT_DIR / "ui_data"
LOG_DIR = DATA_DIR / "logs"
RUN_DIR = DATA_DIR / "run"

DEFAULT_SETTINGS = {
    "theme": "system",            # system | light | dark
    "browser": default_browser(),  # chrome if installed, else edge
    "profile": "",
    "language": "en",
    "out_dir": "output",
    "python": "",                 # empty = the interpreter running this app
    "notifications": True,
    "auto_open_active": True,
    "console_max_lines": 5000,
}

FINAL_STATUSES = ("completed", "interrupted", "failed")


def _write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name, suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def _read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


class Store:
    def __init__(self, root: Path = DATA_DIR) -> None:
        self.root = root
        self.settings_path = root / "settings.json"
        self.jobs_path = root / "jobs.json"
        self.settings = {**DEFAULT_SETTINGS, **_read_json(self.settings_path, {})}
        self.jobs: list[dict] = _read_json(self.jobs_path, [])
        # a job still marked running belongs to an earlier session of the app that ended mid-run
        changed = False
        for job in self.jobs:
            if job.get("status") not in FINAL_STATUSES:
                job["status"] = "interrupted"
                job["note"] = (job.get("note") or "") + " The app was closed while this job was running."
                changed = True
        if changed:
            self.save_jobs()

    # -- settings ----------------------------------------------------------------------------------------
    def get(self, key: str):
        return self.settings.get(key, DEFAULT_SETTINGS.get(key))

    def set(self, key: str, value) -> None:
        self.settings[key] = value
        _write_json(self.settings_path, self.settings)

    # -- jobs --------------------------------------------------------------------------------------------
    def save_jobs(self) -> None:
        _write_json(self.jobs_path, self.jobs)

    def add_job(self, job: dict) -> None:
        self.jobs.insert(0, job)
        self.save_jobs()

    def update_job(self, job: dict) -> None:
        for i, j in enumerate(self.jobs):
            if j["id"] == job["id"]:
                self.jobs[i] = job
                break
        else:
            self.jobs.insert(0, job)
        self.save_jobs()

    def delete_job(self, job_id: str) -> None:
        self.jobs = [j for j in self.jobs if j["id"] != job_id]
        self.save_jobs()

    def job(self, job_id: str) -> dict | None:
        return next((j for j in self.jobs if j["id"] == job_id), None)

    def stats(self) -> dict:
        finished = [j for j in self.jobs if j.get("status") in FINAL_STATUSES]
        return {
            "total": len(self.jobs),
            "records": sum(int(j.get("records") or 0) for j in self.jobs),
            "completed": sum(j.get("status") == "completed" for j in finished),
            "unsuccessful": sum(j.get("status") in ("failed", "interrupted") for j in finished),
        }

    def avg_seconds_per_window(self) -> tuple[float | None, int]:
        """Average wall time per processed search window over past jobs (it includes the time you spent on the
        CAPTCHA), and how many jobs it is based on."""
        jobs = [j for j in self.jobs if j.get("status") in ("completed", "interrupted")
                and int(j.get("windows_done") or 0) > 0 and float(j.get("scrape_seconds") or 0) > 0]
        if not jobs:
            return None, 0
        secs = sum(float(j["scrape_seconds"]) for j in jobs)
        wins = sum(int(j["windows_done"]) for j in jobs)
        return secs / wins, len(jobs)

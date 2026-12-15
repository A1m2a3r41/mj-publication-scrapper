"""Duration estimate for a job, from past windows' real timings (CAPTCHA time, seconds per record) and past
record volumes per day, with defaults from real runs when there is no history yet."""
from __future__ import annotations

from statistics import median

from mj_ui.bridge import SITE_RESULT_LIMIT

DEFAULT_SECONDS_PER_RECORD = 4.0   # real runs: 200 records in ~13 min including the CAPTCHA
DEFAULT_CAPTCHA_SECONDS = 45.0


def _history(jobs: list[dict]) -> dict:
    spr, cap, per_day = [], [], {}
    for job in jobs:
        pub_type = (job.get("request") or {}).get("pub_type", "all")
        filtered = bool((job.get("request") or {}).get("district") or (job.get("request") or {}).get("nipc")
                        or (job.get("request") or {}).get("entity"))
        for w in job.get("windows") or []:
            if w.get("captcha_seconds"):
                cap.append(float(w["captcha_seconds"]))
            if w.get("scrape_seconds") and w.get("records", 0) >= 5:
                spr.append(float(w["scrape_seconds"]) / w["records"])
            # volume per day is only known from windows that were read completely and not capped
            if w.get("status") in ("completed", "empty") and not filtered:
                per_day.setdefault(pub_type, []).append(w.get("records", 0) / max(w.get("days", 1), 1))
    return {"spr": median(spr) if spr else None, "captcha": median(cap) if cap else None,
            "per_day": {k: median(v) for k, v in per_day.items()}, "samples": len(spr)}


def estimate(windows: list[tuple], pub_type: str, filtered: bool, jobs: list[dict]) -> dict:
    """windows: [(date_from, date_to), ...]. Returns seconds and records (expected and worst case)."""
    h = _history(jobs)
    spr = h["spr"] or DEFAULT_SECONDS_PER_RECORD
    captcha = h["captcha"] or DEFAULT_CAPTCHA_SECONDS
    rate = None if filtered else h["per_day"].get(pub_type)
    expected_records = upper_records = 0
    for a, b in windows:
        days = (b - a).days + 1
        expected_records += SITE_RESULT_LIMIT if rate is None else min(SITE_RESULT_LIMIT, round(rate * days))
        upper_records += SITE_RESULT_LIMIT
    n = len(windows)
    return {
        "captcha_solves": n,
        "expected_records": expected_records,
        "expected_records_is_cap": rate is None,  # no volume history: assume every window is full
        "max_records": upper_records,
        "expected_seconds": round(n * captcha + expected_records * spr),
        "max_seconds": round(n * captcha + upper_records * spr),
        "seconds_per_record": round(spr, 2),
        "captcha_seconds": round(captcha),
        "basis": "history" if h["samples"] else "defaults",
        "history_windows": h["samples"],
    }

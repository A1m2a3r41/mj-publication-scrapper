"""Per-window audit trail, read from the scraper's output.

The scraper counts every window it got through as "processed", including skipped ones and ones that hit the
site's result cap. The dashboard keeps them apart, so a partial window is never counted as completed:

  completed    every result page was read
  empty        the site reported no publications for this window
  capped       exactly SITE_RESULT_LIMIT results: the site shows no more than that per search, so the window is
               read as far as the site allows. It counts as complete, with a note that more may exist
               (an optional day-by-day retry reads them in finer pieces)
  partial      a result page did not load, so the window stopped early
  skipped      skipped by the user (no CAPTCHA solved, nothing read)
  interrupted  the job was stopped (or the browser closed) while this window was running
  not_run      never reached
"""
from __future__ import annotations

import re
from datetime import date

from mj_ui.progress import RE_PAGE, RE_ROW, RE_WINDOW, RE_WINDOW_DONE

COMPLETE = ("completed", "empty", "capped")
INCOMPLETE = ("partial", "skipped", "interrupted", "not_run")
FINISHED = COMPLETE + ("partial", "skipped")
RE_PAGE_FAILED = re.compile(r"^page (\d+) did not load")


def new_windows(ranges: list[tuple[date, date]], segment: int, start_index: int) -> list[dict]:
    return [{
        "index": start_index + i, "segment": segment, "date_from": a.isoformat(), "date_to": b.isoformat(),
        "days": (b - a).days + 1, "status": "pending", "records": 0, "pages": 0, "captcha_attempts": 0,
        "started_at": None, "ended_at": None, "captcha_seconds": None, "scrape_seconds": None, "note": "",
    } for i, (a, b) in enumerate(ranges)]


class WindowTracker:
    def __init__(self, windows: list[dict]) -> None:
        self.windows = windows
        self.offset = 0
        self.current: dict | None = None
        self._scrape_started: float | None = None
        self._page_failed = False

    def begin_segment(self, segment: int) -> None:
        idx = [w["index"] for w in self.windows if w["segment"] == segment]
        self.offset = min(idx) if idx else 0
        self.current = None

    def feed(self, line: str, now: float) -> bool:
        s = line.strip()
        w = self.current
        if m := RE_WINDOW.match(s):
            n = self.offset + int(m.group(1)) - 1
            if not 0 <= n < len(self.windows):
                return False
            w = self.current = self.windows[n]
            if w["status"] == "captcha":   # same window again after a CAPTCHA timeout
                w["captcha_attempts"] += 1
            else:
                w.update(status="captcha", started_at=now, captcha_attempts=1)
                self._page_failed = False
            return True
        if w is None:
            return False
        if m := RE_PAGE.match(line):
            if w["status"] == "captcha":
                w["captcha_seconds"] = round(now - (w["started_at"] or now), 1)
                self._scrape_started = now
                w["status"] = "scraping"
            w["pages"] = max(w["pages"], int(m.group(1)))
        elif RE_ROW.match(line):
            w["records"] += 1
        elif m := RE_PAGE_FAILED.match(s):
            self._page_failed = True
            w["note"] = f"Result page {m.group(1)} did not load; the window stopped there."
        elif RE_WINDOW_DONE.search(s):
            w["status"] = "partial" if self._page_failed else "completed"
            self._close(w, now)
        elif s.startswith("WARNING: exactly"):
            w["status"] = "capped"
            w["note"] = ("Read up to the site's limit of 200 results per search. The site shows no more, so further "
                         "publications may exist; search day by day (or a narrower category/district) to look for them.")
        elif s.startswith("the site reports no publications"):
            w["status"] = "empty"
            self._close(w, now)
        elif s == "window skipped.":
            w["status"] = "skipped"
            w["note"] = w["note"] or "Skipped: no search was run for this window."
            self._close(w, now)
        elif s.startswith("Stopped by you") or s.startswith("The browser window was closed"):
            self.interrupt(now, "Stopped" if s.startswith("Stopped") else "The browser window was closed")
        else:
            return False
        return True

    def _close(self, w: dict, now: float) -> None:
        w["ended_at"] = now
        if self._scrape_started and w["status"] in ("completed", "partial", "capped"):
            w["scrape_seconds"] = round(now - self._scrape_started, 1)
        self._scrape_started = None

    def interrupt(self, now: float, why: str) -> None:
        w = self.current
        if w and w["status"] in ("captcha", "scraping"):
            w["status"] = "interrupted"
            w["note"] = f"{why} while this window was running" + (
                f"; {w['records']} record(s) from it were saved." if w["records"] else ".")
            self._close(w, now)

    def finalize(self, now: float) -> None:
        self.interrupt(now, "The job ended")
        for w in self.windows:
            if w["status"] == "pending":
                w["status"] = "not_run"


def counts(windows: list[dict]) -> dict:
    c = {"total": len(windows), "complete": 0, "finished": 0, "incomplete": 0, "capped": 0}
    for w in windows:
        c["capped"] += w["status"] == "capped"
        c["complete"] += w["status"] in COMPLETE
        c["finished"] += w["status"] in FINISHED
        c["incomplete"] += w["status"] in INCOMPLETE
    return c

"""Turns the scraper's console output into progress figures. Only values the scraper prints are used; the one
assumption is the site's own cap of SITE_RESULT_LIMIT results (10 pages of 20) per search, which the scraper
itself relies on, used as the upper bound for progress inside a window."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .bridge import SITE_RESULT_LIMIT

RE_PERIOD = re.compile(r"^Period (\S+) -> (\S+): (\d+) search window")
RE_WINDOW = re.compile(r"^=== Window (\d+)/(\d+): (\S+) -> (\S+) ===")
RE_PAGE = re.compile(r"^\s+page (\d+): (\d+) row")
RE_ROW = re.compile(r"^\s+\[(\d+)/(\d+)\]\s")
RE_WINDOW_DONE = re.compile(r"window done: (\d+) row\(s\); total so far (\d+)")
RE_FINAL = re.compile(r"^(\d+)/(\d+) window\(s\) processed, (\d+) publication")
RE_TRANSLATED = re.compile(r"^(\d+) record\(s\) -> (.+)$")

ROWS_PER_PAGE = 20
MAX_PAGES_PER_SEARCH = max(SITE_RESULT_LIMIT // ROWS_PER_PAGE, 1)

# Stages of a job, in order. The scraper's part repeats "captcha" and "scrape" once per search window.
STAGES = [
    ("prepare", "Prepare"),
    ("captcha", "Search & CAPTCHA"),
    ("scrape", "Scraping data"),
    ("save", "Saving files"),
    ("verify", "Organizing & verifying"),
    ("translate", "English copy"),
    ("done", "Done"),
]
STAGE_INDEX = {key: i for i, (key, _) in enumerate(STAGES)}


@dataclass
class ProgressState:
    total_windows: int = 0
    current_window: int = 0
    window_from: str = ""
    window_to: str = ""
    windows_done: int = 0
    records: int = 0
    window_records: int = 0      # rows extracted in the window being scraped now
    page: int = 0
    page_rows: int = 0
    row: int = 0
    stage: str = "prepare"
    phase: str = "Starting"
    waiting_captcha: bool = False
    warnings: list[str] = field(default_factory=list)
    stopped_by_user: bool = False
    browser_closed: bool = False
    error: str = ""
    final_seen: bool = False
    csv_path: str = ""
    json_path: str = ""
    _paths_expected: int = 0

    @property
    def percent(self) -> int:
        """Completed search windows only (exact)."""
        return int(round(100 * self.windows_done / self.total_windows)) if self.total_windows else 0

    @property
    def window_fraction(self) -> float:
        """Share of the current window extracted, against the site's 200-result cap (an upper bound: a window
        with fewer results finishes early and jumps to 100%)."""
        if self.stage != "scrape" or not self.window_records:
            return 0.0
        return min(self.window_records / SITE_RESULT_LIMIT, 0.99)

    @property
    def scrape_fraction(self) -> float:
        """Estimated share of the scraping work done, 0..1."""
        if not self.total_windows:
            return 0.0
        done = self.windows_done + (self.window_fraction if self.windows_done < self.total_windows else 0)
        return min(done / self.total_windows, 1.0)

    def _window_finished(self) -> None:
        self.windows_done += 1
        self.window_records = 0
        self.waiting_captcha = False
        # after the last window the scraper goes straight to saving its files and closing the browser
        if self.total_windows and self.windows_done >= self.total_windows:
            self.stage = "save"

    def feed(self, line: str) -> bool:
        """Update from one output line. Returns True if anything visible changed."""
        s = line.strip()
        if self._paths_expected and s:
            if s.lower().endswith(".csv"):
                self.csv_path = s
            elif s.lower().endswith(".json"):
                self.json_path = s
            self._paths_expected -= 1
            return True
        if not s:
            return False

        if m := RE_PERIOD.match(s):
            self.total_windows = int(m.group(3))
            self.stage, self.phase = "prepare", "Launching the browser"
        elif s.startswith("Copying") and "profile" in s:
            self.stage, self.phase = "prepare", "Copying the browser profile"
        elif m := RE_WINDOW.match(s):
            self.current_window, self.total_windows = int(m.group(1)), int(m.group(2))
            self.window_from, self.window_to = m.group(3), m.group(4)
            self.page = self.page_rows = self.row = self.window_records = 0
            self.waiting_captcha = False
            self.stage, self.phase = "captcha", "Opening the search page"
        elif s.startswith("Switched to the") or s.startswith("Form pre-filled"):
            self.stage, self.phase = "captcha", "Pre-filling the search form"
        elif s.startswith(">>> In the browser"):
            self.waiting_captcha = True
            self.stage, self.phase = "captcha", "Waiting for you to solve the CAPTCHA"
        elif s.startswith("[diagnostic]"):
            self.warnings.append(f"Window {self.current_window}: the page reloaded without results; "
                                 "solve the CAPTCHA again and press Search.")
        elif s.startswith("[alert]"):
            self.warnings.append(f"Window {self.current_window}: site alert: {s[7:].strip()}")
        elif s.startswith("No results within"):
            self.phase = "CAPTCHA timeout: reloading the search page"
        elif m := RE_PAGE.match(line):
            self.waiting_captcha = False
            self.page, self.page_rows, self.row = int(m.group(1)), int(m.group(2)), 0
            self.stage, self.phase = "scrape", "Extracting publication details"
        elif m := RE_ROW.match(line):
            self.row = int(m.group(1))
            self.records += 1
            self.window_records += 1
            self.stage, self.phase = "scrape", "Extracting publication details"
        elif m := RE_WINDOW_DONE.search(s):
            self.records = int(m.group(2))
            self._window_finished()
            self.phase = "Window finished" if self.stage != "save" else "Saving CSV and JSON, closing the browser"
        elif s.startswith("the site reports no publications for this window"):
            self._window_finished()
            self.phase = "Window finished (no publications)" if self.stage != "save" else \
                "Saving CSV and JSON, closing the browser"
        elif s == "window skipped.":
            self._window_finished()
            self.phase = "Window skipped" if self.stage != "save" else "Saving CSV and JSON, closing the browser"
        elif s.startswith("WARNING: exactly"):
            self.warnings.append(f"Window {self.current_window} ({self.window_from} -> {self.window_to}) hit the "
                                 f"site's {SITE_RESULT_LIMIT}-result limit and is probably incomplete. Use fewer "
                                 "days per window (Advanced options) or a narrower type/district.")
        elif s.startswith("Stopped by you"):
            self.stopped_by_user = True
            self.waiting_captcha = False
            self.stage, self.phase = "save", "Stopping: saving the records collected so far"
        elif s.startswith("The browser window was closed"):
            self.browser_closed = True
            self.waiting_captcha = False
            self.stage, self.phase = "save", "Browser closed: saving the records collected so far"
        elif m := RE_FINAL.match(s):
            self.windows_done, self.total_windows, self.records = map(int, m.groups())
            self.final_seen = True
            self._paths_expected = 2
            self.stage, self.phase = "save", "Files written; the scraper is exiting"
        elif s.startswith("Could not launch") or s.startswith("Could not prepare") or s.startswith("No Firefox profile") \
                or s.startswith("--window-days must"):
            self.error = s
        elif s.startswith("Traceback"):
            self.error = self.error or "The scraper stopped with a Python error (see the console)."
        else:
            return False
        return True

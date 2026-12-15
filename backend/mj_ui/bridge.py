"""Everything the UI knows about the CLI scraper.

Accepted values (publication types, output fields, window size) and the period/window arithmetic are read
from mj_search_selenium.py itself, so the UI always builds the same command line a user would type.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from dataclasses import asdict, dataclass, fields
from datetime import date
from pathlib import Path

APP_NAME = "MJ Publications Scraper"

# Packaged build (PyInstaller, see packaging/): "MJ Publications Scraper.exe" is the app, "mj_worker.exe" next to
# it runs the bundled scripts the way `python -u script.py` does, and the user's files live in
# Documents\MJ Publications Scraper.
FROZEN = bool(getattr(sys, "frozen", False))


def _documents_dir() -> Path:
    """The user's Documents folder, also when Windows has moved it (e.g. into OneDrive)."""
    try:
        import ctypes
        from ctypes import wintypes
        buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
        if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0 and buf.value:  # CSIDL_PERSONAL
            return Path(buf.value)
    except (AttributeError, OSError):
        pass
    return Path.home() / "Documents"


APP_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))  # where the scripts are
if FROZEN:
    PROJECT_DIR = _documents_dir() / APP_NAME  # working directory: relative output folders are inside it
    PROJECT_DIR.mkdir(parents=True, exist_ok=True)
    WORKER_EXE = Path(sys.executable).with_name("mj_worker.exe")
else:
    PROJECT_DIR = APP_DIR
    WORKER_EXE = None
# Command-line details (option names, the Command line box) on the New job page: shown when running from source,
# hidden in the packaged app, whose users never see the command line.
SHOW_CLI = not FROZEN and os.environ.get("MJ_UI_PLAIN") != "1"
SCRAPER = APP_DIR / "mj_search_selenium.py"
TRANSLATOR = APP_DIR / "translate_output.py"
CHILD_RUNNER = Path(__file__).resolve().parent / "child_runner.py"

if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

import mj_search_selenium as scraper  # noqa: E402  (main() is guarded: importing has no side effects)

PUB_TYPES: dict[str, str] = scraper.PUB_TYPES
FIELDS: list[str] = scraper.FIELDS
MAX_WINDOW_DAYS: int = scraper.MAX_WINDOW_DAYS
SITE_RESULT_LIMIT: int = scraper.SITE_RESULT_LIMIT

# Readable names for the scraper's --type values (taken from the comments next to PUB_TYPES).
_PUB_TYPE_LABELS = {
    "all": "All publication types",
    "commercial": "Commercial registry acts and foundation registrations",
    "other": "Other publications (notices, convocations, resolutions, announcements)",
    "associations": "Associations and foundations (incorporation, amendment, dissolution)",
    "solidarity": "Social solidarity associations and foundations",
    "parents": "Parents' associations",
    "foundations": "Foundation notifications",
}


def pub_type_label(key: str) -> str:
    return _PUB_TYPE_LABELS.get(key, key.replace("_", " ").capitalize())


# --browser and --language choices of the scraper's argument parser.
BROWSERS = {"chrome": "Google Chrome", "edge": "Microsoft Edge", "firefox": "Mozilla Firefox"}
LANGUAGES = {"en": "English version of the site", "pt": "Portuguese version of the site"}

# The site's own district list (ctl00_ContentPlaceHolderMain_comboDadosPubDistrito). --district selects the
# option by its visible text, so these must match the site exactly.
DISTRICTS = [
    "Aveiro", "Beja", "Braga", "Bragança", "Castelo Branco", "Coimbra", "Évora", "Faro", "Guarda", "Leiria",
    "Lisboa", "Portalegre", "Porto", "Santarém", "Setúbal", "Viana do Castelo", "Vila Real", "Viseu",
    "Ilha da Madeira", "Ilha de Porto Santo", "Ilha de Santa Maria", "Ilha de São Miguel", "Ilha Terceira",
    "Graciosa", "Ilha de São Jorge", "Ilha do Pico", "Ilha do Faial", "Ilha das Flores", "Ilha do Corvo",
]

PERIOD_PRESETS = [("1w", "Last week"), ("1m", "Last month"), ("6m", "Last 6 months"), ("1y", "Last year")]

FIELD_LABELS = {
    "nif_nipc": "NIF/NIPC",
    "entity_name": "Entity",
    "publication_date": "Publication date",
    "registration_number": "Registration no.",
    "company_name": "Company name",
    "legal_nature": "Legal nature",
    "registered_office": "Registered office",
    "capital": "Capital",
    "publication_type": "Publication type",
    "publication_content": "Publication content",
    "publication_type_en": "Publication type (EN)",
    "publication_content_en": "Publication content (EN)",
}


def field_label(name: str) -> str:
    return FIELD_LABELS.get(name, name.replace("_", " ").capitalize())


def fmt_dmy(d: date) -> str:
    return scraper.fmt(d)


def fmt_long(d: date) -> str:
    return f"{d.day} {d:%B %Y}"


def python_executable(configured: str = "") -> str:
    """Interpreter for child processes: the configured one, else this one (python.exe rather than pythonw.exe,
    so the child gets normal standard streams)."""
    exe = Path(configured or sys.executable)
    if exe.name.lower() == "pythonw.exe" and (exe.parent / "python.exe").is_file():
        exe = exe.parent / "python.exe"
    return str(exe)


def child_command(script: Path, configured_python: str = "", via_runner: bool = True) -> list[str]:
    """Command that runs `script` like `python -u script`: with Python from source, through child_runner.py
    (Stop support, clean exit) when via_runner; in the packaged app, always through mj_worker.exe."""
    if FROZEN:
        return [str(WORKER_EXE), str(script)]
    py = python_executable(configured_python)
    return [py, "-u", str(CHILD_RUNNER), str(script)] if via_runner else [py, "-u", str(script)]


def default_browser() -> str:
    """Chrome when it is installed, else Edge (part of Windows 10/11)."""
    roots = [os.environ.get(v, "") for v in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")]
    if any(r and (Path(r) / "Google" / "Chrome" / "Application" / "chrome.exe").is_file() for r in roots):
        return "chrome"
    return "edge"


def resolve_out_dir(out_dir: str) -> Path:
    """The scraper runs with the project folder as working directory, as on the command line (packaged app:
    Documents\\MJ Publications Scraper)."""
    p = Path(out_dir or "output").expanduser()
    return p if p.is_absolute() else PROJECT_DIR / p


# ----------------------------------------------------------------------------------------------- job config

@dataclass
class JobConfig:
    period_mode: str = "preset"        # preset | custom | days
    period_spec: str = "1m"            # --period value when period_mode == preset
    date_from: str = ""                # ISO yyyy-mm-dd, custom mode
    date_to: str = ""                  # ISO yyyy-mm-dd, custom mode
    days: int = 7                      # --days value when period_mode == days
    pub_type: str = "all"
    district: str = ""
    nipc: str = ""
    entity: str = ""
    browser: str = "chrome"
    profile: str = ""
    language: str = "en"
    out_dir: str = "output"
    window_days: int = MAX_WINDOW_DAYS
    timeout: int = 0
    translate_inline: bool = False     # scraper's own --translate (adds *_en columns, Google Translate)
    post_translate: bool = False       # run translate_output.py on the result files afterwards
    json_only: bool = False            # scraper's --json-only: the JSON is the only (temporary) output file
    post_translate_content: bool = False  # ... with --content

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "JobConfig":
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in (d or {}).items() if k in known})

    # -- period ------------------------------------------------------------------------------------------
    def _namespace(self) -> argparse.Namespace:
        ns = argparse.Namespace(date_from=None, date_to=None, period=None, days=7)
        if self.period_mode == "custom":
            ns.date_from = fmt_dmy(date.fromisoformat(self.date_from))
            ns.date_to = fmt_dmy(date.fromisoformat(self.date_to))
        elif self.period_mode == "days":
            ns.days = int(self.days)
        else:
            ns.period = self.period_spec
        return ns

    def resolve(self) -> tuple[date, date, list[tuple[date, date]]]:
        """(start, end, windows) exactly as the scraper computes them. Raises ValueError."""
        start, end = scraper.resolve_period(self._namespace())
        return start, end, scraper.date_windows(start, end, int(self.window_days))

    def period_text(self) -> str:
        if self.period_mode == "custom":
            return "Custom date range"
        if self.period_mode == "days":
            return f"Last {self.days} days"
        return dict(PERIOD_PRESETS).get(self.period_spec, f"Period {self.period_spec}")

    # -- command line ------------------------------------------------------------------------------------
    def cli_args(self) -> list[str]:
        ns = self._namespace()
        args: list[str] = []
        if self.period_mode == "custom":
            args += ["--from", ns.date_from, "--to", ns.date_to]
        elif self.period_mode == "days":
            args += ["--days", str(ns.days)]
        else:
            args += ["--period", self.period_spec]
        args += ["--type", self.pub_type]
        if self.district:
            args += ["--district", self.district]
        if self.nipc.strip():
            args += ["--nipc", self.nipc.strip()]
        if self.entity.strip():
            args += ["--entity", self.entity.strip()]
        args += ["--browser", self.browser]
        if self.profile.strip():
            args += ["--profile", self.profile.strip()]
        args += ["--language", self.language]
        args += ["--out", self.out_dir or "output"]
        if int(self.window_days) != MAX_WINDOW_DAYS:
            args += ["--window-days", str(int(self.window_days))]
        if int(self.timeout) > 0:
            args += ["--timeout", str(int(self.timeout))]
        if self.translate_inline:
            args.append("--translate")
        if self.json_only:
            args.append("--json-only")
        return args

    def display_command(self) -> str:
        return subprocess.list2cmdline(["python", SCRAPER.name, *self.cli_args()])

    # -- validation --------------------------------------------------------------------------------------
    def validate(self) -> list[str]:
        errors: list[str] = []
        if self.period_mode == "custom":
            try:
                d_from, d_to = date.fromisoformat(self.date_from), date.fromisoformat(self.date_to)
                if d_from > d_to:
                    errors.append("The start date is after the end date.")
                if d_to > date.today():
                    errors.append("The end date is in the future.")
            except ValueError:
                errors.append("Choose both a start and an end date.")
        elif self.period_mode == "days" and int(self.days) < 1:
            errors.append("Number of days must be at least 1.")
        if self.pub_type not in PUB_TYPES:
            errors.append(f"Unknown publication type {self.pub_type!r}.")
        if self.browser not in BROWSERS:
            errors.append(f"Unknown browser {self.browser!r}.")
        if self.language not in LANGUAGES:
            errors.append(f"Unknown site language {self.language!r}.")
        if self.district and self.district not in DISTRICTS:
            errors.append(f"District {self.district!r} is not on the site's list.")
        if self.nipc.strip() and not self.nipc.strip().isdigit():
            errors.append("NIF/NIPC must contain digits only.")
        if not 1 <= int(self.window_days) <= MAX_WINDOW_DAYS:
            errors.append(f"Days per search window must be between 1 and {MAX_WINDOW_DAYS}.")
        if int(self.timeout) < 0:
            errors.append("CAPTCHA timeout cannot be negative.")
        if self.profile.strip():
            try:  # the scraper's own lookup (read-only, nothing is copied here)
                if self.browser == "firefox":
                    scraper.find_firefox_profile(self.profile.strip())
                else:
                    scraper.find_chromium_profile(self.browser, self.profile.strip())
            except (OSError, KeyError) as e:
                errors.append(f"Browser profile: {e}")
        if not errors:
            try:
                self.resolve()
            except ValueError as e:
                errors.append(str(e))
        return errors

    def expected_outputs(self) -> tuple[Path, Path]:
        start, end, _ = self.resolve()
        stem = f"publications_{start:%Y%m%d}_{end:%Y%m%d}"
        out = resolve_out_dir(self.out_dir)
        return out / f"{stem}.csv", out / f"{stem}.json"


# ----------------------------------------------------------------------------------------- browser profiles

def detect_profiles(browser: str) -> list[tuple[str, str]]:
    """(value for --profile, description) of the browser profiles on this machine, read-only."""
    found: list[tuple[str, str]] = []
    try:
        if browser == "firefox":
            base = Path(os.environ.get("APPDATA", "")) / "Mozilla" / "Firefox" / "Profiles"
            if base.is_dir():
                found = [(d.name, d.name.split(".", 1)[-1]) for d in sorted(base.iterdir()) if d.is_dir()]
        else:
            base = Path(os.environ.get("LOCALAPPDATA", "")).joinpath(*scraper.CHROMIUM_USER_DATA[browser])
            state = base / "Local State"
            if state.is_file():
                cache = json.loads(state.read_text(encoding="utf-8"))["profile"]["info_cache"]
                found = [(folder, str(info.get("name", ""))) for folder, info in sorted(cache.items())]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass
    return found

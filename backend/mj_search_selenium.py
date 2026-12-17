"""
Selenium scraper for https://publicacoes.mj.pt/Pesquisa.aspx (publication details, in 10-day windows).

Workflow
  1. The requested period (a week, months, years...) is split into windows of at most 10 days.
  2. For each window the script opens the search page, pre-fills the form, and WAITS. You will see the
     reCAPTCHA section on the page in the open browser window: solve it yourself, and once it is solved
     click the Search button yourself. (The script never touches the captcha and does not click Search.)
  3. When the results grid appears, for every row it clicks 'Conteúdo', reads the publication details from the
     window that opens, closes that window, and goes on with the next row.
  4. When every row of a grid page is done it moves to the next page (up to 20 rows per page), and when the
     last page is done it moves on to the next 10-day window (back to step 2).
  5. The browser stays open until the whole period has been extracted. Results are written to CSV + JSON
     as they come in, so nothing is lost if you stop early (Ctrl+C) or close the window.

Each window needs one captcha solve + one Search click by you. While waiting, press Enter in this terminal to skip a window
(for example when the site says there are no publications for it).

Drives your INSTALLED Chrome, Edge or Firefox (Selenium Manager downloads the matching driver automatically
the first time; needs internet).

Usage examples
    python mj_search_selenium.py --period 1w                     # last week  -> 1 window
    python mj_search_selenium.py --period 1m                     # last month -> 3-4 windows
    python mj_search_selenium.py --period 6m --type commercial   # last 6 months
    python mj_search_selenium.py --period 1y                     # last year  -> ~37 windows
    python mj_search_selenium.py --from 01/01/2026 --to 31/03/2026
    python mj_search_selenium.py --days 10                       # last 10 days (as before)
    python mj_search_selenium.py --period 1m --language pt       # scrape the Portuguese version of the site
    python mj_search_selenium.py --browser firefox --profile default-release --period 1m
    python mj_search_selenium.py --browser chrome --profile Default
"""
from __future__ import annotations

import argparse
import calendar
import csv
import json
import os
import random
import re
import shutil
import sys
import tempfile
import threading
import time
import unicodedata
from datetime import date, datetime, timedelta
from pathlib import Path

from selenium import webdriver
from selenium.common.exceptions import (
    NoSuchWindowException,
    TimeoutException,
    UnexpectedAlertPresentException,
    WebDriverException,
)
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import Select, WebDriverWait

import recaptcha_checkbox_screenshot as shot

URL = "https://publicacoes.mj.pt/Pesquisa.aspx"
P = "ctl00_ContentPlaceHolderMain_"  # ASP.NET control id prefix (no '#')

PUB_TYPES = {
    "all": "0",             # Todos os actos
    "commercial": "1",      # Publicação de Atos de Registo Comercial e de Registo de Fundações
    "other": "3",           # Outras Publicações (Avisos/Convocatórias/Deliberações/Anúncios)
    "associations": "4",    # Associações e Fundações (Constituição/Alteração/Dissolução)
    "solidarity": "5",      # Assoc. e Fundações de Solidariedade Social ...
    "parents": "6",         # Associações de Pais
    "foundations": "8",     # Notificações de Fundações
}

# Output columns, in order (one record per publication, filled from its 'Conteúdo' details window).
FIELDS = [
    "nif_nipc",             # NIF/NIPC
    "entity_name",          # Entidade
    "publication_date",     # Data Publicação
    "registration_number",  # Nº de Matrícula/NIPC
    "company_name",         # Firma/Denominação
    "legal_nature",         # Natureza Jurídica
    "registered_office",    # Sede
    "capital",              # Capital
    "publication_type",     # Tipo de Publicação
    "publication_content",  # Conteúdo da publicação
]

MAX_WINDOW_DAYS = 10       # the site is searched in windows of at most this many days
MAX_PAGES = 500            # hard safety stop per window
AUTO_CLICK_SEARCH = False  # the script never clicks Search; set True to restore the automatic click
CLICK_DELAY_RANGE_S = (1.0, 2.0)  # random pause before each FORM click: language link, dates, type, Search
SCRAPE_CLICK_DELAY_RANGE_S = (0.3, 0.5)  # random pause before each SCRAPING click: 'Conteúdo', next page
DIAG_AFTER_S = 3.0         # page reloaded without a results grid: wait this long, then print what the page says
DETAIL_TIMEOUT_S = 20      # max wait for the 'Conteúdo' window to open and show its fields
MAX_DEBUG_FILES = 10       # cap on saved debug HTML files per run
SITE_RESULT_LIMIT = 200    # the site seems to return at most this many results (10 pages x 20) per search

# A results-page message that means "this window has no publications" (Portuguese and English).
NO_RESULTS_RE = re.compile(
    r"n[ãa]o (foram|existem|h[áa]) .{0,40}(resultad|registo|publica)|nenhum(a)? (resultad|registo|publica)"
    r"|sem resultados|no (results|records|publications)|0 (resultados|results)", re.I)


def parse_args() -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--from", dest="date_from", help="start date dd/mm/yyyy")
    ap.add_argument("--to", dest="date_to", help="end date dd/mm/yyyy (default: today)")
    ap.add_argument("--period",
                    help="length of the period ending at --to, if --from is not given: N followed by d (days), "
                         "w (weeks), m (months) or y (years), e.g. 2w, 3m, 1y")
    ap.add_argument("--days", type=int, default=7,
                    help="if neither --from nor --period is given: look back N days (default 7)")
    ap.add_argument("--window-days", type=int, default=MAX_WINDOW_DAYS,
                    help=f"days per search window (1-{MAX_WINDOW_DAYS}, default {MAX_WINDOW_DAYS})")
    ap.add_argument("--type", choices=PUB_TYPES, default="all", help="publication type (default: all)")
    ap.add_argument("--nipc", help="NIF/NIPC (tax ID)")
    ap.add_argument("--entity", help="entity name")
    ap.add_argument("--district", help="district name exactly as on the site, e.g. Lisboa, Porto")
    ap.add_argument("--out", default="output", help="output folder (default: ./output)")
    ap.add_argument("--browser", choices=["chrome", "edge", "firefox"], default="chrome",
                    help="installed browser to drive (default: chrome)")
    ap.add_argument("--profile",
                    help="start from your own browser profile (keeps its extensions, logins and settings). "
                         "Firefox: a profile folder path, or part of a profile name such as 'default-release' "
                         "(looked up in %%APPDATA%%\\Mozilla\\Firefox\\Profiles). "
                         "Chrome/Edge: a profile folder name such as 'Default' or 'Profile 1', its display name "
                         "such as 'Work', or a full path to the profile folder "
                         "(looked up in %%LOCALAPPDATA%%\\Google\\Chrome\\User Data or ...\\Microsoft\\Edge\\User Data). "
                         "The profile is COPIED to a temporary folder first, so your real profile is never "
                         "modified; the copy is deleted afterwards. Close the browser first.")
    ap.add_argument("--headless", action="store_true",
                    help="no window (only useful for testing the form pre-fill; you cannot solve the captcha)")
    ap.add_argument("--json-only", action="store_true",
                    help="write only the JSON file (record by record, so a stopped run keeps everything); no CSV")
    ap.add_argument("--translate", action="store_true",
                    help="also add English translations of publication_type and publication_content "
                         "(needs: pip install deep-translator; sends that public text to Google Translate)")
    ap.add_argument("--language", choices=["en", "pt"], default="en",
                    help="site language to scrape in: en = English version (default), pt = Portuguese version. "
                         "The script switches the site to it on every window if it shows the other language.")
    ap.add_argument("--keep-portuguese", dest="language", action="store_const", const="pt",
                    help="same as --language pt")
    ap.add_argument("--manual-search", action="store_true",
                    help="(kept for compatibility; Search is always pressed by you)")
    ap.add_argument("--timeout", type=int, default=0,
                    help="max seconds to wait for you to solve the captcha and press Search in one window "
                         "(default 0 = no limit). On timeout the window's search page is reloaded and you can retry.")
    return ap.parse_args()


def click_delay(scraping: bool = False) -> float:
    return random.uniform(*(SCRAPE_CLICK_DELAY_RANGE_S if scraping else CLICK_DELAY_RANGE_S))


def pause_before_click(scraping: bool = False) -> None:
    """Form clicks wait CLICK_DELAY_RANGE_S; data-extraction clicks (scraping=True) wait SCRAPE_CLICK_DELAY_RANGE_S."""
    time.sleep(click_delay(scraping))


def safe_point() -> None:
    """Pause support for the web dashboard. When the file named by MJ_PAUSE_FILE exists, wait here until it is
    removed. Called only between two publications and before a window's search page is opened, so nothing is
    half-done while paused. On the command line MJ_PAUSE_FILE is not set and this returns at once. Stop (Ctrl+C)
    still works while paused."""
    pause_file = os.environ.get("MJ_PAUSE_FILE")
    if not pause_file or not os.path.exists(pause_file):
        return
    print("Paused at a safe point; waiting to resume.", flush=True)
    while os.path.exists(pause_file):
        time.sleep(0.5)
    print("Resumed.", flush=True)


def fmt(d: date) -> str:
    return d.strftime("%d/%m/%Y")


# ----------------------------------------------------------------------------------------- period / windows

def parse_dmy(s: str) -> date:
    return datetime.strptime(s.strip(), "%d/%m/%Y").date()


def shift_months(d: date, months: int) -> date:
    y, m = divmod(d.month - 1 + months, 12)
    y, m = d.year + y, m + 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def period_start(spec: str, end: date) -> date:
    """'10d' / '2w' / '3m' / '1y' -> first day of a period of exactly that length ending on `end` (inclusive)."""
    m = re.fullmatch(r"\s*(\d+)\s*([dwmy])\s*", spec.lower())
    if not m or int(m.group(1)) < 1:
        raise ValueError(f"--period {spec!r}: use N followed by d, w, m or y, e.g. 10d, 2w, 3m, 1y")
    n, unit = int(m.group(1)), m.group(2)
    if unit == "d":
        return end - timedelta(days=n - 1)
    if unit == "w":
        return end - timedelta(days=7 * n - 1)
    return shift_months(end, -n if unit == "m" else -12 * n) + timedelta(days=1)


def resolve_period(a: argparse.Namespace) -> tuple[date, date]:
    end = parse_dmy(a.date_to) if a.date_to else date.today()
    if a.date_from:
        start = parse_dmy(a.date_from)
    elif a.period:
        start = period_start(a.period, end)
    else:
        start = end - timedelta(days=a.days)
    if start > end:
        raise ValueError(f"start date {fmt(start)} is after end date {fmt(end)}")
    return start, end


def date_windows(start: date, end: date, size: int) -> list[tuple[date, date]]:
    """Split [start, end] into consecutive, non-overlapping windows of at most `size` days (both ends inclusive)."""
    windows, cur = [], start
    while cur <= end:
        w_end = min(cur + timedelta(days=size - 1), end)
        windows.append((cur, w_end))
        cur = w_end + timedelta(days=1)
    return windows


def find_firefox_profile(spec: str) -> Path:
    """Resolve --profile: an existing folder, or a name fragment under %APPDATA%\\Mozilla\\Firefox\\Profiles."""
    p = Path(spec).expanduser()
    if p.is_dir():
        return p
    base = Path(os.environ.get("APPDATA", "")) / "Mozilla" / "Firefox" / "Profiles"
    matches = sorted(d for d in base.glob(f"*{spec}*") if d.is_dir()) if base.is_dir() else []
    if len(matches) == 1:
        return matches[0]
    if not matches:
        found = [d.name for d in base.iterdir() if d.is_dir()] if base.is_dir() else []
        raise FileNotFoundError(f"No Firefox profile matching {spec!r}. Profiles found: {found or 'none'}")
    raise FileNotFoundError(f"{spec!r} matches several profiles: {[m.name for m in matches]}. Be more specific.")


TARGET_SITE = "publicacoes.mj.pt"  # the only site whose per-site storage the copied profile needs
PROFILE_COPY_PREFIXES = ("mj_ff_profile_", "mj_chromium_profile_")
STALE_PROFILE_COPY_SECONDS = 12 * 3600


def remove_stale_profile_copies() -> None:
    """Delete temporary profile copies left behind by earlier runs that crashed or were killed. Only copies
    older than STALE_PROFILE_COPY_SECONDS are removed, so a job running in parallel keeps its own."""
    cutoff = time.time() - STALE_PROFILE_COPY_SECONDS
    for prefix in PROFILE_COPY_PREFIXES:
        for d in Path(tempfile.gettempdir()).glob(f"{prefix}*"):
            try:
                if d.is_dir() and d.stat().st_mtime < cutoff:
                    shutil.rmtree(d, ignore_errors=True)
            except OSError:
                pass


def copy_profile(src: Path) -> Path:
    """Copy a Firefox profile to a temp folder, skipping caches, lock files and the per-site storage of every
    site except TARGET_SITE (that storage can be gigabytes: offline caches, IndexedDB of other web apps).
    Cookies, logins and preferences live outside storage/ and are kept. A failed copy is removed."""
    dst = Path(tempfile.mkdtemp(prefix="mj_ff_profile_")) / "profile"
    base_ignore = shutil.ignore_patterns(
        "cache2", "startupCache", "thumbnails", "shader-cache", "crashes", "minidumps", "datareporting",
        "lock", "parent.lock", ".parentlock", "*.tmp",
    )

    def ignore(dirpath: str, names: list[str]) -> set[str]:
        skip = set(base_ignore(dirpath, names))
        here = Path(dirpath)
        if here == src / "storage":
            skip |= {"temporary", "to-be-removed", "archives"} & set(names)
        elif here == src / "storage" / "default":
            skip |= {n for n in names if TARGET_SITE not in n}
        return skip

    print(f"Copying Firefox profile '{src.name}' to a temporary folder (original is not modified)...")
    try:
        shutil.copytree(src, dst, ignore=ignore, ignore_dangling_symlinks=True, dirs_exist_ok=True)
    except BaseException:
        shutil.rmtree(dst.parent, ignore_errors=True)
        raise
    return dst


CHROMIUM_USER_DATA = {  # under %LOCALAPPDATA%
    "chrome": ("Google", "Chrome", "User Data"),
    "edge": ("Microsoft", "Edge", "User Data"),
}


def find_chromium_profile(browser: str, spec: str) -> tuple[Path, str]:
    """Resolve --profile for Chrome/Edge to (user-data folder, profile folder name). `spec` may be a full
    path to a profile folder, a profile folder name ('Default', 'Profile 1') or its display name ('Work')."""
    p = Path(spec).expanduser()
    if p.is_absolute() and p.is_dir():
        return p.parent, p.name
    base = Path(os.environ.get("LOCALAPPDATA", "")).joinpath(*CHROMIUM_USER_DATA[browser])
    if not base.is_dir():
        raise FileNotFoundError(f"{browser} user-data folder not found: {base}")
    if (base / spec).is_dir():
        return base, spec
    try:  # display names live in 'Local State' -> profile.info_cache
        cache = json.loads((base / "Local State").read_text(encoding="utf-8"))["profile"]["info_cache"]
        names = {folder: str(info.get("name", "")) for folder, info in cache.items()}
    except (OSError, ValueError, KeyError, AttributeError):
        names = {d.name: "" for d in base.iterdir() if d.is_dir() and (d / "Preferences").is_file()}
    want = spec.lower()
    matches = [f for f, n in names.items() if want == f.lower() or want in n.lower()]
    if len(matches) == 1:
        return base, matches[0]
    listing = [f"{f} ({n})" if n else f for f, n in names.items()]
    if not matches:
        raise FileNotFoundError(f"No {browser} profile matching {spec!r}. Profiles found: {listing or 'none'}")
    raise FileNotFoundError(f"{spec!r} matches several profiles: {matches}. Be more specific.")


def copy_chromium_profile(user_data: Path, profile_name: str) -> Path:
    """Copy one Chrome/Edge profile (plus 'Local State', which holds the cookie-decryption key) into a fresh
    temporary user-data folder, skipping caches. Files locked by a running browser are skipped, not fatal."""
    root = Path(tempfile.mkdtemp(prefix="mj_chromium_profile_")) / "user-data"
    root.mkdir()
    local_state = user_data / "Local State"
    if local_state.is_file():
        shutil.copy2(local_state, root / "Local State")
    skipped: list[str] = []

    def copy_file(src: str, dst: str):
        try:
            return shutil.copy2(src, dst)
        except OSError:
            skipped.append(src)

    ignore = shutil.ignore_patterns(
        "Cache", "Code Cache", "GPUCache", "GrShaderCache", "ShaderCache", "DawnCache", "Service Worker",
        "Media Cache", "Crashpad", "BrowserMetrics*", "Singleton*", "lockfile", "LOCK", "*.tmp",
    )
    print(f"Copying profile '{profile_name}' to a temporary folder (original is not modified)...")
    try:
        shutil.copytree(user_data / profile_name, root / profile_name, ignore=ignore, copy_function=copy_file,
                        ignore_dangling_symlinks=True, dirs_exist_ok=True)
    except shutil.Error:
        pass  # per-file problems are tolerated; the browser recreates what is missing
    if skipped:
        print(f"  skipped {len(skipped)} locked/unreadable file(s) (is the browser still open?)")
    return root

HERE = Path(__file__).resolve().parent
EXT_DIR = HERE / "extensions" / "captchaplugin"
PROFILE = HERE / "output" / "edge_ext_profile"
WANT = {"enabled": True, "autoclick": False, "images": True}  # popup checkbox ids -> desired state


def install_extension(profile: Path = PROFILE, ext_dir: Path = EXT_DIR, settings: dict = WANT) -> tuple[webdriver.Edge, str]:
    """One call does it all: start Edge with the unpacked extension loaded, find its id, and set its popup
    configuration (Solver enabled / Auto-click buttons / Solve image challenges) and verify it was saved.
    Returns (driver, extension_id). Branded Chrome (>=137) ignores --load-extension; Edge still honours it."""
    opts = webdriver.EdgeOptions()
    opts.add_argument("--window-size=1280,900")
    opts.add_argument(f"--user-data-dir={profile}")
    opts.add_argument(f"--disable-extensions-except={ext_dir}")
    opts.add_argument(f"--load-extension={ext_dir}")
    opts.add_experimental_option("excludeSwitches", ["enable-logging", "disable-extensions"])
    driver = webdriver.Edge(options=opts)
    try:
        ext_id = None
        for _ in range(20):  # the extension's background page shows up a moment after start
            for t in driver.execute_cdp_cmd("Target.getTargets", {})["targetInfos"]:
                m = re.match(r"chrome-extension://([a-p]{32})/background\.js", t["url"])
                if m:
                    ext_id = m.group(1)
            if ext_id:
                break
            time.sleep(0.5)
        if not ext_id:
            raise RuntimeError("The extension did not load (this browser build may block --load-extension).")

        popup = f"chrome-extension://{ext_id}/popup.html"
        driver.get(popup)
        time.sleep(1.0)  # the popup loads the stored settings into its checkboxes
        for el_id, want in settings.items():
            box = driver.find_element(By.ID, el_id)
            if box.is_selected() != want:
                driver.execute_script("arguments[0].click()", box)  # fires 'change' -> settings::update
                time.sleep(0.3)
        time.sleep(1.0)
        driver.get(popup)  # reload to verify they were persisted
        time.sleep(1.0)
        state = {i: driver.find_element(By.ID, i).is_selected() for i in settings}
        print("Extension id:", ext_id, "| settings:", state)
        if state != settings:
            raise RuntimeError(f"settings not applied, wanted {settings}")
        return driver, ext_id
    except BaseException:
        driver.quit()
        raise


def make_driver(name: str, headless: bool, profile_dir: Path | None = None,
                profile_name: str | None = None) -> WebDriver:
    """Start the browser.

    The driver (geckodriver/chromedriver/msedgedriver) is started with close_fds, so it does not inherit this
    process's handles: otherwise, on Windows, a driver left running keeps our output pipe open, and a program
    reading our output (the dashboard) never sees us end. If starting is interrupted (Ctrl+C or the dashboard's
    Stop), the driver is stopped instead of being left behind."""
    if name == "firefox":
        o = webdriver.FirefoxOptions()
        if profile_dir:
            o.add_argument("-profile")
            o.add_argument(str(profile_dir))
        o.set_preference("intl.accept_languages", "pt-PT, pt")
        o.set_preference("dom.disable_open_during_load", False)  # let the 'Conteúdo' window open
        if headless:
            o.add_argument("-headless")
        service, start = webdriver.FirefoxService(popen_kw={"close_fds": True}), webdriver.Firefox
    else:
        o = webdriver.EdgeOptions() if name == "edge" else webdriver.ChromeOptions()
        o.add_argument("--lang=pt-PT")
        o.add_argument("--start-maximized")
        o.add_argument("--disable-popup-blocking")  # let the 'Conteúdo' window open
        if profile_dir:  # Chrome/Edge: a copied user-data folder plus which profile inside it to open
            o.add_argument(f"--user-data-dir={profile_dir}")
            o.add_argument(f"--profile-directory={profile_name}")
        if headless:
            o.add_argument("--headless=new")
        if name == "edge":
            service, start = webdriver.EdgeService(popen_kw={"close_fds": True}), webdriver.Edge
        else:
            service, start = webdriver.ChromeService(popen_kw={"close_fds": True}), webdriver.Chrome
    try:
        return start(options=o, service=service)
    except BaseException:  # Selenium itself cleans up only after an Exception, not after Ctrl+C
        if getattr(service, "process", None) is not None:
            try:
                service.stop()
            except Exception:
                pass
        raise


def type_masked_date(driver: WebDriver, element_id: str, value: str) -> None:
    """The date boxes use a jQuery input mask (99/99/9999): type digits only."""
    box = driver.find_element(By.ID, element_id)
    pause_before_click()
    box.click()
    box.send_keys(Keys.CONTROL, "a")
    box.send_keys(Keys.DELETE)
    box.send_keys(value.replace("/", ""))


LANGUAGES = {  # code -> (CSS selector of the link to that version, name)
    "en": ('a[href*="en-us" i]', "English"),
    "pt": ('a[href*="pt-pt" i]', "Portuguese"),
}


def switch_language(driver: WebDriver, lang: str) -> None:
    """Make sure the site shows the requested language: click its 'English Version' / 'Versão Portuguesa' link
    (an ASP.NET postback) if the page currently shows the other one. Labels, buttons and the reCAPTCHA widget
    follow the language; district names and the result rows are Portuguese in both."""
    selector, name = LANGUAGES[lang]
    links = driver.find_elements(By.CSS_SELECTOR, selector)
    if not links and lang == "pt":  # fall back to the link text ('Versão Portuguesa')
        links = [e for e in driver.find_elements(By.TAG_NAME, "a") if "portugu" in (e.text or "").lower()]
    if not links:
        return  # no link to that version: the page already shows it
    wait = WebDriverWait(driver, 30)
    link = links[0]
    try:
        driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", link)
        pause_before_click()
        try:
            link.click()
        except WebDriverException as e:  # e.g. a banner or the menu's pop-out lies over the link
            print(f"  language link not clickable ({type(e).__name__}); retrying with a JavaScript click.")
            driver.execute_script("arguments[0].click();", link)
        wait.until(EC.staleness_of(link))
        btn = wait.until(EC.presence_of_element_located((By.ID, P + "btSearch")))
    except WebDriverException as e:  # TimeoutException included: never lose the window over the language
        print(f"WARNING: could not switch the site to the {name} version ({type(e).__name__}); "
              "continuing in the language it shows. The records are the same in both versions.")
        return
    print(f"Switched to the {name} version (search button now reads '{btn.get_attribute('value')}').")


def fill_form(driver: WebDriver, a: argparse.Namespace, d_from: str, d_to: str) -> None:
    wait = WebDriverWait(driver, 30)
    wait.until(EC.presence_of_element_located((By.ID, P + "btSearch")))

    # District first: changing it triggers a postback that reloads the page.
    if a.district:
        combo = driver.find_element(By.ID, P + "comboDadosPubDistrito")
        Select(combo).select_by_visible_text(a.district)
        wait.until(EC.staleness_of(combo))
        wait.until(EC.presence_of_element_located((By.ID, P + "btSearch")))

    if a.nipc:
        driver.find_element(By.ID, P + "txtDadosPubNif").send_keys(a.nipc)
    if a.entity:
        driver.find_element(By.ID, P + "txtDadosPubEntidade").send_keys(a.entity)

    type_masked_date(driver, P + "txtDataInit", d_from)
    type_masked_date(driver, P + "txtDataFim", d_to)

    radio = driver.find_element(By.CSS_SELECTOR, f'input[name$="rblTipoPub"][value="{PUB_TYPES[a.type]}"]')
    if not radio.is_selected():
        pause_before_click()
        radio.click()
    print(f"Form pre-filled: {d_from} -> {d_to}, type={a.type}"
          + (f", NIPC={a.nipc}" if a.nipc else "")
          + (f", entity={a.entity}" if a.entity else "")
          + (f", district={a.district}" if a.district else ""))

def click_checkbox_by_screenshot(driver):
    """One call: wait for the widget to paint, take a screenshot, find the checkbox in the image, convert the
    pixel position to viewport coordinates and click it. Returns the Match (needed to check the tick later),
    or None if the checkbox was not found in the screenshot."""
    shot.wait_for_widget(driver)
    img = shot.screenshot(driver)
    m = shot.locate_checkbox(img)
    if m is None:
        return None
    scale = img.shape[1] / driver.execute_script("return window.innerWidth")  # screenshot px -> CSS px
    shot.click_viewport(driver, m.cx / scale, m.cy / scale)
    return m


TOKEN_JS = """const t = document.querySelector('textarea[name="g-recaptcha-response"]');
return t ? t.value : "";"""


DIAG_JS = r"""(() => {
  const txt = e => (e.innerText || '').replace(/\s+/g, ' ').trim();
  const shown = e => e.offsetParent !== null && txt(e);
  const messages = [], seen = new Set();
  const add = e => {
    const t = txt(e);
    if (t && t.length < 400 && !seen.has(t)) { seen.add(t); messages.push((e.id ? '#' + e.id + ': ' : '') + t); }
  };
  // elements that look like message / validation labels
  document.querySelectorAll('[role="alert"], [id*="lbl" i], [id*="msg" i], [id*="message" i], [id*="erro" i], ' +
      '[id*="valid" i], [class*="erro" i], [class*="message" i], [class*="valid" i]')
    .forEach(e => { if (shown(e)) add(e); });
  // red text (typical for error messages)
  document.querySelectorAll('span, div, font, p, label').forEach(e => {
    if (e.children.length || !shown(e)) return;
    const m = getComputedStyle(e).color.match(/\d+/g);
    if (m && +m[0] > 150 && +m[1] < 80 && +m[2] < 80) add(e);
  });
  const val = id => { const e = document.getElementById('__P__' + id); return e ? e.value : null; };
  const tok = document.querySelector('textarea[name="g-recaptcha-response"]');
  return {url: location.href, title: document.title, messages: messages,
          captchaTokenLength: tok ? tok.value.length : null,
          form: {from: val('txtDataInit'), to: val('txtDataFim'), nipc: val('txtDadosPubNif'),
                 entity: val('txtDadosPubEntidade')}};
})()""".replace("__P__", P)


def diagnose_no_results(driver: WebDriver, out_dir: Path, auto_search: bool) -> dict:
    """The page reloaded (search submitted) but there is no results grid: print every message the page
    shows, what it now holds in the form fields, whether the captcha token was reset, and save a screenshot.
    Returns what was found (empty dict if the page could not be inspected)."""
    try:
        info = driver.execute_script("return " + DIAG_JS)
        shot = out_dir / "debug_after_search.png"
        driver.save_screenshot(str(shot))
    except NoSuchWindowException:
        raise
    except WebDriverException as e:
        print(f"[diagnostic] could not inspect the page: {type(e).__name__}")
        return {}
    msgs = info.get("messages") or []
    if any(NO_RESULTS_RE.search(m) for m in msgs):
        return info  # the caller reports "no publications in this window"
    print(f"\n[diagnostic] The page reloaded {DIAG_AFTER_S:g}s ago but shows no results grid.")
    print(f"  url: {info.get('url')}")
    print(f"  form values the page now holds: {info.get('form')}")
    print(f"  captcha token present: {bool(info.get('captchaTokenLength'))} "
          "(empty = the widget was reset, e.g. the server did not accept the previous token)")
    if msgs:
        print("  messages shown on the page:")
        for m in msgs:
            print(f"    - {m}")
    else:
        print("  no message / validation text found on the page.")
    print(f"  screenshot: {shot}")
    print("  -> solve the captcha again to retry" + ("" if auto_search else " and press Search")
          + ", or press Enter here to skip this window.\n")
    return info


def click_search(driver: WebDriver) -> None:
    """Click the search button (id ...btSearch; its label is 'Search' in English, 'Pesquisar' in
    Portuguese). Scrolls it into view first; if a normal click is blocked (overlay of the closing
    captcha challenge, not interactable...), falls back to a JavaScript click."""
    btn = driver.find_element(By.ID, P + "btSearch")
    print(f"Clicking '{btn.get_attribute('value')}'...")
    driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", btn)
    pause_before_click()
    try:
        btn.click()
    except WebDriverException as e:
        print(f"  normal click failed ({type(e).__name__}); retrying with a JavaScript click.")
        driver.execute_script("arguments[0].click();", btn)


class EnterWatcher:
    """Background reader for this terminal: every Enter you press sets `pressed` (used to skip a window)."""

    def __init__(self) -> None:
        self.pressed = threading.Event()
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self) -> None:
        while True:
            try:
                input()
            except (EOFError, OSError):  # no terminal attached: the skip key is simply unavailable
                return
            self.pressed.set()


# ------------------------------------------------------------------------------------------- results grid

# Data rows: <tr> of a results grid table with 5+ direct <td> cells whose first cell is a date
# (Date, NIF/NIPC, Entity, Municipality, Act/Fact, then the Conteúdo / Documento cells). Rows of nested tables
# (the pager) and header rows (<th>) never match. Several grid tables on one page are all read, in order.
_GRID_ROWS = r"""
  let grids = Array.from(document.querySelectorAll('table[id*="gvSearchResult"]'));
  if (!grids.length) grids = Array.from(document.querySelectorAll('[id*="gvSearchResult"] table'));
  const DATE = /^\s*(\d{4}-\d{2}-\d{2}|\d{2}[\/.-]\d{2}[\/.-]\d{4})/;
  const rows = [];
  for (const g of grids) {
    for (const tr of g.querySelectorAll('tr')) {
      if (tr.closest('table') !== g) continue;
      const tds = tr.querySelectorAll(':scope > td');
      if (tds.length >= 5 && DATE.test(tds[0].innerText)) rows.push(tr);
    }
  }
  const cells = tr => Array.from(tr.querySelectorAll(':scope > td')).slice(0, 5)
      .map(td => td.innerText.replace(/\s+/g, ' ').trim());
"""
ROW_CELLS_JS = "(() => {" + _GRID_ROWS + "  return rows.map(cells);\n})()"
ROW_ELEMENT_JS = "return (() => {" + _GRID_ROWS + "  return rows[arguments[0]] || null;\n}).apply(null, arguments)"
GRID_PRESENT_JS = """return !!document.querySelector('table[id*="gvSearchResult"] td, [id*="gvSearchResult"] table td');"""

# The 'Conteúdo' control of one row: preferably the clickable whose text/title/id/href says conteúdo/content,
# otherwise the first clickable in the 6th cell (the one right after Act/Fact).
CONTENT_BUTTON_JS = r"""
const tr = arguments[0];
const clickables = Array.from(tr.querySelectorAll('a, button, input[type=image], input[type=button], input[type=submit]'));
const describe = e => [e.innerText, e.value, e.title, e.alt, e.id, e.name, e.getAttribute('aria-label'),
                       e.getAttribute('href'), e.getAttribute('onclick')].filter(Boolean).join(' ');
let el = clickables.find(e => /conte[uú]do|conteudo|content/i.test(describe(e)) && !/documento|document/i.test(describe(e)));
if (!el) {
  const tds = tr.querySelectorAll(':scope > td');
  if (tds.length > 5) el = tds[5].querySelector('a, button, input');
}
return el || null;
"""

# Link to grid page n (numeric pager: __doPostBack(...,'Page$n'), also the '...' links), or 'Next' if there is one.
PAGER_LINK_JS = r"""
const n = arguments[0];
const arg = a => (a.getAttribute('href') || '') + ' ' + (a.getAttribute('onclick') || '');
const links = Array.from(document.querySelectorAll('a')).filter(a => /Page\$/.test(arg(a)));
let hit = links.find(a => { const m = /Page\$(\d+)\b/.exec(arg(a)); return m && +m[1] === n; });
if (!hit) hit = links.find(a => /Page\$Next/.test(arg(a)));
return hit || null;
"""


def read_rows(driver: WebDriver) -> list[list[str]]:
    return driver.execute_script("return " + ROW_CELLS_JS) or []


def go_to_page(driver: WebDriver, n: int, previous_first_row: list[str]) -> bool:
    """Open grid page `n` via its pager link. Returns False when there is no such page (last page done)."""
    link = driver.execute_script(PAGER_LINK_JS, n)
    if link is None:
        return False
    pause_before_click(scraping=True)
    try:
        link.click()
    except WebDriverException:
        driver.execute_script("arguments[0].click();", link)
    try:  # the pager is an ASP.NET postback: the old link goes stale when the page reloads
        WebDriverWait(driver, 30).until(EC.staleness_of(link))
        WebDriverWait(driver, 30).until(lambda d: read_rows(d))
    except TimeoutException:
        print(f"  page {n} did not load in 30s; stopping this window here.")
        return False
    rows = read_rows(driver)
    # Guard against an endless loop if the grid did not actually advance.
    return bool(rows) and rows[0] != previous_first_row


def wait_for_results(driver: WebDriver, timeout_s: int, auto_search: bool, out_dir: Path,
                     skip: threading.Event) -> str:
    """Wait for the results grid. The captcha is solved, and Search pressed, by YOU in the browser window (the
    automatic click is off unless AUTO_CLICK_SEARCH is True). Returns:
      'grid'    - the results grid appeared
      'empty'   - the page reloaded with a 'no results' message (nothing to extract in this window)
      'skip'    - you pressed Enter in the terminal
      'timeout' - nothing happened within timeout_s
    If the page reloads without a grid for another reason (the site rejected the search) it prints a diagnostic
    and keeps waiting. Raises NoSuchWindowException if the window is closed."""
    deadline = time.monotonic() + timeout_s if timeout_s else None
    clicked = False
    started = False          # becomes True after the first poll; a missing page marker afterwards = reload
    reloaded_at: float | None = None
    while True:
        if skip.is_set():
            return "skip"
        try:
            if driver.execute_script(GRID_PRESENT_JS):
                return "grid"
            # window.__mjSeen survives only until the page reloads (the search is an ASP.NET postback)
            if not driver.execute_script("const s = window.__mjSeen; window.__mjSeen = true; return !!s;") and started:
                reloaded_at, clicked = time.monotonic(), False  # allow a new attempt after re-solving
            started = True
            if reloaded_at and time.monotonic() - reloaded_at > DIAG_AFTER_S:
                reloaded_at = None
                info = diagnose_no_results(driver, out_dir, auto_search)
                if any(NO_RESULTS_RE.search(m) for m in info.get("messages") or []):
                    return "empty"
                continue
            if AUTO_CLICK_SEARCH and auto_search and not clicked and driver.execute_script(TOKEN_JS):
                print("Captcha solved -> clicking Search after a short pause...")
                click_search(driver)
                clicked = True
        except NoSuchWindowException:
            raise
        except UnexpectedAlertPresentException as e:  # JS alert()/confirm(): often how the site reports a problem
            print(f"[alert] {e.alert_text or str(e).splitlines()[0]}")
        except WebDriverException:
            pass  # page is mid-reload (ASP.NET postback): try again
        if deadline and time.monotonic() > deadline:
            return "timeout"
        time.sleep(0.5)


# --------------------------------------------------------------------------------------- 'Conteúdo' details

# Label/value pairs from the details page: table rows (label cell + value cells), <dt>/<dd>, and short
# label-like elements followed by a sibling element. The page text is returned too, as a fallback.
DETAIL_JS = r"""
const clean = s => (s || '').replace(/ /g, ' ').replace(/[ \t]+/g, ' ').replace(/\s*\n\s*/g, '\n').trim();
const pairs = [];
document.querySelectorAll('tr').forEach(tr => {
  const cells = Array.from(tr.children).filter(c => c.tagName === 'TD' || c.tagName === 'TH');
  if (cells.length >= 2) pairs.push([clean(cells[0].innerText), clean(cells.slice(1).map(c => c.innerText).join('\n'))]);
});
document.querySelectorAll('dt').forEach(dt => {
  const dd = dt.nextElementSibling;
  if (dd && dd.tagName === 'DD') pairs.push([clean(dt.innerText), clean(dd.innerText)]);
});
document.querySelectorAll('label, span, b, strong, th, div').forEach(e => {
  if (e.children.length) return;
  const t = clean(e.innerText);
  if (!t || t.length > 60) return;
  const sib = e.nextElementSibling;
  if (sib) pairs.push([t, clean(sib.innerText)]);
});
// the publication text itself: <td id="ctl00_ContentPlaceHolderMain_tdTextoPub" class="tdConteudoPub">
const bodyEl = document.querySelector('[id$="tdTextoPub"], .tdConteudoPub');
return {pairs: pairs, text: clean(document.body ? document.body.innerText : ''), url: location.href,
        body: bodyEl ? clean(bodyEl.innerText) : '', ready: document.readyState};
"""


def norm(s: str) -> str:
    """Lower-case, accents removed, 'Nº' -> 'no', trailing ':' and extra spaces removed."""
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    return re.sub(r"\s+", " ", s).strip(" :\t\n-")


# Detail-page label -> field. Checked in order; the first rule that matches a label wins.
LABEL_RULES: list[tuple[str, object]] = [
    ("publication_content", lambda n: "conteudo" in n or "content" in n),
    ("publication_type", lambda n: n.startswith("tipo") or "type" in n),
    ("publication_date", lambda n: n.startswith("data") or "date" in n),
    ("registration_number", lambda n: "matricula" in n or "registration" in n),
    ("nif_nipc", lambda n: "nif" in n or "nipc" in n or "tax" in n),
    ("company_name", lambda n: "firma" in n or "denominacao" in n or "company" in n
                               or n.startswith("associacao") or n.startswith("fundacao")),
    ("legal_nature", lambda n: "natureza" in n or "legal" in n),
    ("registered_office", lambda n: n.startswith("sede") or "office" in n),
    ("capital", lambda n: n.startswith("capital") or "share capital" in n),
    ("entity_name", lambda n: n.startswith("entidade") or n.startswith("entity")),
]
EMPTY_VALUES = {"", "-", "--", "n/a", "na", "null", "none", "nao especificado", "nao especificada",
                "not specified", "nao definido", "nao aplicavel", "not applicable"}


def label_field(label: str) -> str | None:
    n = norm(label)
    if not n or len(n) > 45:
        return None
    for field, rule in LABEL_RULES:
        if rule(n):
            return field
    return None


def clean_value(field: str, value: str | None) -> str | None:
    if value is None:
        return None
    v = re.sub(r"[ \t]+", " ", value).strip()
    if norm(v) in EMPTY_VALUES:
        return None
    if field == "publication_date":  # dd/mm/yyyy or dd-mm-yyyy -> yyyy-mm-dd
        m = re.match(r"(\d{2})[/.-](\d{2})[/.-](\d{4})", v)
        if m:
            v = f"{m.group(3)}-{m.group(2)}-{m.group(1)}"
    return v


def map_detail(data: dict) -> dict:
    """Turn the label/value pairs (and, for anything still missing, 'Label: value' or 'Label\\nvalue' lines
    of the page text) into {field: value}."""
    found: dict[str, str | None] = {}

    def put(field: str | None, value: str | None) -> None:
        if field == "nif_nipc" and "nif_nipc" in found:
            field = "registration_number"  # the body's 'NIPC:' / 'Nº de Matrícula/NIPC:' after the header's NIF
        if field and field not in found and value:
            v = clean_value(field, value)
            if v:
                found[field] = v

    for label, value in data.get("pairs") or []:
        if value and norm(value) != norm(label):
            put(label_field(label), value)
    text = data.get("text") or ""
    lines = [ln.strip() for ln in text.split("\n") if ln.strip()]
    for i, line in enumerate(lines):
        label, sep, rest = line.partition(":")
        if sep and rest.strip():  # 'Label: value'
            put(label_field(label), rest)
        elif not re.search(r"\d", line):
            # 'Label' on one line, value on the next (unless the next line is itself a label). A line with digits
            # already holds its value ('NIF/NIPC 501475052'): taking the next line would store the entity name.
            value = lines[i + 1] if i + 1 < len(lines) else None
            if value and label_field(value) is None:
                put(label_field(line), value)

    # 'Publica-se o seguinte:' <type> 'relativamente à entidade:'
    m = re.search(r"Publica-se o seguinte:\s*(.+?)\s+relativamente [àa] entidade", text, re.S | re.I)
    if m:
        found["publication_type"] = clean_value("publication_type", m.group(1))
    # The publication text: the page's text cell (td#..._tdTextoPub), also inside an embedded frame. Failing
    # that, the page text from 'Publica-se ...' up to the footer ('Desenvolvimento: <IGFEJ logo>', 'Help Desk'),
    # and failing that, the text of any embedded frame.
    parts = [data.get("body")] + list(data.get("frames_body") or [])
    if not any(p and p.strip() for p in parts):
        m = re.search(r"^(Publica-se\b.*?)(?=^Desenvolvimento\b|^Help[ -]Desk\b|\Z)", text, re.S | re.I | re.M)
        parts = [m.group(1)] if m else list(data.get("frames_text") or [])
    content = "\n".join(p.strip() for p in parts if p and p.strip())
    if content:
        found["publication_content"] = clean_value("publication_content", content)
    return found


class DebugSaver:
    def __init__(self, out_dir: Path) -> None:
        self.dir = out_dir / "debug"
        self.count = 0

    def save(self, name: str, html: str) -> None:
        if self.count >= MAX_DEBUG_FILES:
            return
        self.dir.mkdir(parents=True, exist_ok=True)
        path = self.dir / name
        path.write_text(html, encoding="utf-8")
        self.count += 1
        print(f"      (saved {path} for inspection)")


def close_extra_windows(driver: WebDriver, main: str) -> None:
    for h in list(driver.window_handles):
        if h != main:
            try:
                driver.switch_to.window(h)
                driver.close()
            except WebDriverException:
                pass
    driver.switch_to.window(main)


def snapshot_detail(driver: WebDriver, with_html: bool = False) -> dict:
    """Label/value pairs and text of the details page, including the text of any embedded (i)frames
    (the publication body may be shown in one)."""
    data = driver.execute_script(DETAIL_JS) or {}
    data["frames_text"], data["frames_body"], html_parts = [], [], []
    if with_html:
        html_parts.append(driver.execute_script("return document.documentElement.outerHTML;"))
    for frame in driver.find_elements(By.CSS_SELECTOR, "iframe, frame"):
        try:
            driver.switch_to.frame(frame)
            sub = driver.execute_script(DETAIL_JS) or {}
            if sub.get("text"):
                data["frames_text"].append(sub["text"])
            if sub.get("body"):
                data["frames_body"].append(sub["body"])
            data["pairs"] = (data.get("pairs") or []) + (sub.get("pairs") or [])
            if with_html:
                html_parts.append(driver.execute_script("return document.documentElement.outerHTML;"))
        except WebDriverException:
            pass
        finally:
            driver.switch_to.default_content()
    if with_html:
        data["html"] = "\n<!-- ======== frame ======== -->\n".join(html_parts)
    return data


def read_detail_page(driver: WebDriver) -> tuple[dict, dict]:
    """Poll the details page until it has finished loading and its text stopped changing (the publication
    body can arrive after the header), or DETAIL_TIMEOUT_S passes."""
    deadline = time.monotonic() + DETAIL_TIMEOUT_S
    data: dict = {}
    fields: dict = {}
    previous, unchanged = None, 0
    while True:
        try:
            data = snapshot_detail(driver)
            fields = map_detail(data)
            signature = (data.get("text"), tuple(data.get("frames_text") or []))
            unchanged = unchanged + 1 if signature == previous else 0
            previous = signature
            if data.get("ready") == "complete" and len(fields) >= 3:
                # done once the content is there, or once the page has not changed for ~1.5 s
                # (some publications have no body text: do not wait the full timeout for those)
                if (fields.get("publication_content") and unchanged >= 1) or unchanged >= 3:
                    return fields, data
        except WebDriverException:
            pass  # still loading
        if time.monotonic() > deadline:
            return fields, data
        time.sleep(0.5)


def open_details(driver: WebDriver, main: str, index: int, cells: list[str], debug: DebugSaver) -> dict | None:
    """Click row `index`'s 'Conteúdo', read the details window that opens, close it and return to the results.
    Returns {field: value} or None if the details could not be read."""
    tr = driver.execute_script(ROW_ELEMENT_JS, index)
    if tr is None:
        print("      row not found any more (the grid changed); skipping its details.")
        return None
    current = driver.execute_script(
        "return Array.from(arguments[0].querySelectorAll(':scope > td')).slice(0, 5)"
        ".map(td => td.innerText.replace(/\\s+/g, ' ').trim());", tr)
    if current[:3] != cells[:3]:
        print("      the grid no longer shows this row at the same position; skipping its details.")
        return None
    button = driver.execute_script(CONTENT_BUTTON_JS, tr)
    if button is None:
        print("      no 'Conteúdo' button found in this row.")
        debug.save("row_without_content_button.html", tr.get_attribute("outerHTML"))
        return None

    before, url_before = set(driver.window_handles), driver.current_url
    driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", button)
    pause_before_click(scraping=True)
    try:
        button.click()
    except WebDriverException:
        driver.execute_script("arguments[0].click();", button)

    new_handle, same_tab = None, False
    deadline = time.monotonic() + DETAIL_TIMEOUT_S
    while time.monotonic() < deadline:
        new = set(driver.window_handles) - before
        if new:
            new_handle = new.pop()
            break
        try:
            if driver.current_url != url_before and "Pesquisa.aspx" not in driver.current_url:
                same_tab = True
                break
        except WebDriverException:
            pass
        time.sleep(0.3)

    if new_handle:
        driver.switch_to.window(new_handle)
        try:
            fields, data = read_detail_page(driver)
            if not fields.get("publication_content") or len(fields) < 5:
                data = snapshot_detail(driver, with_html=True)
        finally:
            close_extra_windows(driver, main)
    elif same_tab:  # the details opened in the same tab: read them, then go back to the results
        fields, data = read_detail_page(driver)
        driver.back()
        WebDriverWait(driver, 30).until(lambda d: read_rows(d))
    else:
        print(f"      the 'Conteúdo' window did not open within {DETAIL_TIMEOUT_S}s.")
        return None

    if not fields.get("publication_content") or len(fields) < 5:
        print(f"      {len(fields)} detail field(s) recognised"
              + ("" if fields.get("publication_content") else ", no publication content found") + ".")
        debug.save(f"detail_{norm(cells[1]) or index}_{index}.html",
                   f"<!-- {data.get('url')} -->\n" + (data.get("html") or "")
                   + f"\n<!-- text:\n{data.get('text', '')}\nframes: {data.get('frames_text')}\n-->")
    return fields


def build_record(cells: list[str], details: dict | None) -> dict:
    """One output record: the details window's values, with the grid row filling any gaps
    (Date, NIF/NIPC, Entity, Municipality, Act/Fact)."""
    d = details or {}
    date_s, nif, entity, municipality, act = (cells + [""] * 5)[:5]
    rec = {f: d.get(f) for f in FIELDS}
    rec["nif_nipc"] = rec["nif_nipc"] or clean_value("nif_nipc", nif)
    rec["entity_name"] = rec["entity_name"] or clean_value("entity_name", entity)
    rec["publication_date"] = rec["publication_date"] or clean_value("publication_date", date_s)
    rec["publication_type"] = rec["publication_type"] or clean_value("publication_type", act)
    rec["registered_office"] = rec["registered_office"] or clean_value("registered_office", municipality)
    return rec


# ----------------------------------------------------------------------------------------------- output

class ResultWriter:
    """Writes each record to the CSV as soon as it is extracted (and the JSON after every grid page), so
    nothing is lost if the run is stopped early.

    json_only: no CSV; instead the JSON itself is written record by record (append-only, flushed), so it is just
    as safe. The finished file is byte-for-byte what json.dumps(records, ensure_ascii=False, indent=2) gives; a
    file cut short by a crash lacks only its closing bracket, which mj_ui.output_check.parse_json_list repairs."""

    def __init__(self, out_dir: Path, start: date, end: date, json_only: bool = False) -> None:
        stem = f"publications_{start:%Y%m%d}_{end:%Y%m%d}"
        self.json_only = json_only
        self.csv_path = None if json_only else out_dir / f"{stem}.csv"
        self.json_path = out_dir / f"{stem}.json"
        self.records: list[dict] = []
        if json_only:
            self._f = self.json_path.open("w", encoding="utf-8")  # text mode: same line endings as write_text
            self._f.write("[")
            self._w = None
        else:
            self._f = self.csv_path.open("w", newline="", encoding="utf-8-sig")
            self._w = csv.DictWriter(self._f, fieldnames=FIELDS)
            self._w.writeheader()
        self._f.flush()

    def add(self, rec: dict) -> bool:
        """Every grid row is its own publication (one company can publish several on the same day), so
        records are never merged."""
        self.records.append(rec)
        if self.json_only:
            item = json.dumps(rec, ensure_ascii=False, indent=2).replace("\n", "\n  ")
            self._f.write(("\n  " if len(self.records) == 1 else ",\n  ") + item)
        else:
            self._w.writerow({f: ("" if rec.get(f) is None else rec[f]) for f in FIELDS})
        self._f.flush()
        return True

    def save_json(self) -> None:
        if not self.json_only:  # json_only: the JSON is always up to date
            self.json_path.write_text(json.dumps(self.records, ensure_ascii=False, indent=2), encoding="utf-8")

    def paths(self) -> list[Path]:
        return [p for p in (self.csv_path, self.json_path) if p]

    def finish(self, translate: bool) -> None:
        if self.json_only:
            self._f.write("\n]" if self.records else "]")
            self._f.close()
            if translate and self.records:
                maybe_translate(self.records)
                self.json_path.write_text(json.dumps(self.records, ensure_ascii=False, indent=2), encoding="utf-8")
            return
        self._f.close()
        if translate and self.records:
            fields = FIELDS + maybe_translate(self.records)
            with self.csv_path.open("w", newline="", encoding="utf-8-sig") as f:
                w = csv.DictWriter(f, fieldnames=fields)
                w.writeheader()
                w.writerows({k: ("" if r.get(k) is None else r[k]) for k in fields} for r in self.records)
        self.save_json()


def maybe_translate(records: list[dict]) -> list[str]:
    """Add publication_type_en / publication_content_en. Returns the names of the added columns."""
    try:
        from deep_translator import GoogleTranslator
    except ImportError:
        print("deep-translator not installed -> skipping translation (pip install deep-translator)")
        return []
    tr = GoogleTranslator(source="pt", target="en")
    cache: dict[str, str] = {}
    added = ["publication_type_en", "publication_content_en"]
    for r in records:
        for src_key, dst_key in zip(("publication_type", "publication_content"), added):
            src = r.get(src_key) or ""
            if src not in cache:
                try:
                    cache[src] = tr.translate(src[:4900]) if src else ""
                except Exception as e:  # network/rate limit: keep original text
                    print(f"  translate failed for {src[:60]!r}: {e}")
                    cache[src] = src
            r[dst_key] = cache[src] or None
    return added


# ------------------------------------------------------------------------------------------ per window

def scrape_window(driver: WebDriver, writer: ResultWriter, debug: DebugSaver, label: str) -> tuple[int, int]:
    """Extract every row of every grid page of the current search (details included).
    Returns (rows seen, records written)."""
    main = driver.current_window_handle
    seen = added = 0
    page = 1
    while page <= MAX_PAGES:
        rows = read_rows(driver)
        if not rows:
            if page == 1:
                print("  the grid shows no publication rows.")
                debug.save(f"results_{label}_no_rows.html", driver.page_source)
            break
        print(f"  page {page}: {len(rows)} row(s)")
        for i, cells in enumerate(rows):
            safe_point()
            details = None
            for attempt in (1, 2):  # one retry: a details window that is slow or errors once usually works next
                try:
                    details = open_details(driver, main, i, cells, debug)
                except NoSuchWindowException:
                    driver.switch_to.window(main)  # re-raises if the main window itself is gone
                    details = None
                except WebDriverException as e:  # one bad row (alert, timeout...) must not stop the whole run
                    print(f"      details failed: {type(e).__name__}: {str(e).splitlines()[0][:100]}")
                    try:
                        close_extra_windows(driver, main)
                    except NoSuchWindowException:
                        raise
                    except WebDriverException:
                        pass
                    details = None
                if details is not None or attempt == 2:
                    break
                print("      retrying the details once...")
            rec = build_record(cells, details)
            seen += 1
            added += writer.add(rec)
            status = f"{len(details)} detail fields" if details else "grid values only"
            print(f"    [{i + 1}/{len(rows)}] {rec['publication_date']}  {rec['nif_nipc']}  "
                  f"{(rec['entity_name'] or '')[:40]}  ({status})")
        writer.save_json()
        if not go_to_page(driver, page + 1, rows[0]):
            break
        page += 1
    return seen, added


def describe_copy_error(e: OSError | shutil.Error) -> str:
    """One readable line for a failed profile copy (shutil.Error otherwise lists every file that failed)."""
    if isinstance(e, shutil.Error) and e.args and isinstance(e.args[0], list) and e.args[0]:
        failures = e.args[0]
        first = str(failures[0][-1]) if isinstance(failures[0], tuple) else str(failures[0])
        msg = f"{len(failures)} file(s) could not be copied; first error: {first}"
    else:
        msg = str(e)
    if "No space left" in msg or "not enough space" in msg or getattr(e, "errno", None) == 28:
        msg += (f"\nThe disk holding the temporary folder ({tempfile.gettempdir()}) is full. "
                "Free some space and try again.")
    return msg


def prepare_profile(a: argparse.Namespace) -> tuple[Path | None, str | None]:
    """Copy the requested browser profile to a temp folder. Returns (folder to launch with, Chrome/Edge profile
    folder name) or (None, None) when --profile is not used. Raises RuntimeError with a user-facing message."""
    if not a.profile:
        return None, None
    remove_stale_profile_copies()
    try:
        if a.browser == "firefox":
            copy, name = copy_profile(find_firefox_profile(a.profile)), None
        else:
            user_data, name = find_chromium_profile(a.browser, a.profile)
            copy = copy_chromium_profile(user_data, name)
    except (OSError, shutil.Error) as e:
        raise RuntimeError(f"Could not prepare the {a.browser} profile: {describe_copy_error(e)}") from e
    print(f"Tip: close your normal {a.browser.capitalize()} first so the copied profile files are consistent.")
    return copy, name


def main() -> int:
    a = parse_args()
    if not 1 <= a.window_days <= MAX_WINDOW_DAYS:
        print(f"--window-days must be between 1 and {MAX_WINDOW_DAYS}.")
        return 2
    try:
        start, end = resolve_period(a)
    except ValueError as e:
        print(e)
        return 2
    windows = date_windows(start, end, a.window_days)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)

    print(f"Period {fmt(start)} -> {fmt(end)}: {len(windows)} search window(s) of up to {a.window_days} days.")
    print("Each window needs one captcha solve + Search click by you; the browser stays open until all are done.\n")

    try:
        profile_copy, profile_name = prepare_profile(a)
    except RuntimeError as e:
        print(e)
        return 2

    def cleanup_profile() -> None:
        if profile_copy:
            shutil.rmtree(profile_copy.parent, ignore_errors=True)

    try:
        driver = make_driver(a.browser, a.headless, profile_copy, profile_name)
    except KeyboardInterrupt:
        print("\nStopped by you while the browser was starting; nothing was searched yet.")
        cleanup_profile()
        return 130
    except WebDriverException as e:
        print(f"Could not launch '{a.browser}': {str(e).splitlines()[0]}")
        print("Is it installed, and is this machine online (Selenium Manager downloads the driver)? "
              "Try a different --browser.")
        cleanup_profile()
        return 2

    writer = ResultWriter(out, start, end, json_only=a.json_only)
    debug = DebugSaver(out)
    enter = EnterWatcher()
    done_windows = 0
    capped: list[str] = []
    try:
        for wi, (w_start, w_end) in enumerate(windows, 1):
            label = f"{w_start:%Y%m%d}_{w_end:%Y%m%d}"
            while True:  # retried only on timeout
                safe_point()
                print(f"\n=== Window {wi}/{len(windows)}: {fmt(w_start)} -> {fmt(w_end)} ===")
                driver.get(URL)
                switch_language(driver, a.language)
                fill_form(driver, a, fmt(w_start), fmt(w_end))
                # shot = out / f"form_filled_{label}.png"
                # driver.save_screenshot(str(shot))
                # print(f"Screenshot after filling form: {shot}")
                m = click_checkbox_by_screenshot(driver)
                if m is None:
                    print("Checkbox not found in the screenshot.")
                    return 1
                print(">>> In the browser: solve the captcha, then press Search yourself.")
                print(">>> (Press Enter here to skip this window.)")
                enter.pressed.clear()
                status = wait_for_results(driver, a.timeout, auto_search=not a.manual_search, out_dir=out,
                                          skip=enter.pressed)
                if status == "timeout":
                    print(f"No results within {a.timeout}s -> reloading this window's search page.")
                    continue
                break
            if status == "grid":
                seen, added = scrape_window(driver, writer, debug, label)
                print(f"  window done: {seen} row(s); total so far {len(writer.records)}")
                if seen >= SITE_RESULT_LIMIT:
                    capped.append(f"{fmt(w_start)} -> {fmt(w_end)}")
                    print(f"  WARNING: exactly {seen} results and no further page: the site probably stops at "
                          f"{SITE_RESULT_LIMIT} results per search, so this window is likely INCOMPLETE.")
            elif status == "empty":
                print("  the site reports no publications for this window.")
            else:
                print("  window skipped.")
            done_windows += 1
    except KeyboardInterrupt:
        print("\nStopped by you (Ctrl+C).")
    except NoSuchWindowException:
        print("\nThe browser window was closed.")
    finally:
        writer.finish(a.translate)
        try:
            driver.quit()
        except WebDriverException:
            pass
        cleanup_profile()

    if capped:
        print(f"\n{len(capped)} window(s) reached the {SITE_RESULT_LIMIT}-result limit and are probably incomplete: "
              + ", ".join(capped) + ".\nUse --window-days 1 (or --type / --district) to get fewer results per search.")
    print(f"\n{done_windows}/{len(windows)} window(s) processed, {len(writer.records)} publication(s) saved:"
          + "".join(f"\n  {p}" for p in writer.paths()))
    return 0 if done_windows == len(windows) else 1


if __name__ == "__main__":
    sys.exit(main())

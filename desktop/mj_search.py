"""
Semi-automated search of https://publicacoes.mj.pt/Pesquisa.aspx

The script opens a visible browser, pre-fills the search form, then WAITS while
YOU solve the reobstacles and press "Pesquisar". Once the results grid appears the script
walks through every result page and exports the rows to CSV + JSON.

The obstacles is never touched or bypassed by the script.

Usage examples
    python mj_search.py                          # last 7 days, all publication types
    python mj_search.py --days 2
    python mj_search.py --from 01/12/2026 --to 09/12/2026 --type commercial
    python mj_search.py --nipc 500000000
    python mj_search.py --entity "Exemplo Lda" --district Lisboa
    python mj_search.py --translate              # also translate the Acto/Facto column to English
    python mj_search.py --browser msedge         # installed Edge (or: chrome, chromium, firefox)
"""
from __future__ import annotations

import argparse
import csv
import json
import random
import sys
import threading
import time
from datetime import date, timedelta
from pathlib import Path

from playwright.sync_api import Error as PWError, Page, sync_playwright

URL = "https://publicacoes.mj.pt/Pesquisa.aspx"
P = "#ctl00_ContentPlaceHolderMain_"  # ASP.NET control id prefix

# English name -> value of the rblTipoPub radio button
PUB_TYPES = {
    "all": "0",             # Todos os actos
    "commercial": "1",      # Publicação de Atos de Registo Comercial e de Registo de Fundações
    "other": "3",           # Outras Publicações (Avisos/Convocatórias/Deliberações/Anúncios)
    "associations": "4",    # Associações e Fundações (Constituição/Alteração/Dissolução)
    "solidarity": "5",      # Assoc. e Fundações de Solidariedade Social ...
    "parents": "6",         # Associações de Pais
    "foundations": "8",     # Notificações de Fundações
}

# Portuguese column header -> English
HEADERS_EN = ["Date", "NIF/NIPC", "Entity", "Municipality", "Act/Fact"]

MAX_PAGES = 500  # hard safety stop
AUTO_CLICK_SEARCH = False  # the script never clicks Search; set True to restore the automatic click
CLICK_DELAY_RANGE_S = (1.0, 2.0)  # random pause before EVERY click the script makes (seconds)
DIAG_AFTER_S = 3.0  # page reloaded without a results grid: wait this long, then print what the page says


def parse_args() -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--from", dest="date_from", help="start date dd/mm/yyyy")
    ap.add_argument("--to", dest="date_to", help="end date dd/mm/yyyy (default: today)")
    ap.add_argument("--days", type=int, default=7, help="if --from is not given: look back N days (default 7)")
    ap.add_argument("--type", choices=PUB_TYPES, default="all", help="publication type (default: all)")
    ap.add_argument("--nipc", help="NIF/NIPC (tax ID)")
    ap.add_argument("--entity", help="entity name")
    ap.add_argument("--district", help="district name exactly as on the site, e.g. Lisboa, Porto")
    ap.add_argument("--out", default="output", help="output folder (default: ./output)")
    ap.add_argument("--translate", action="store_true",
                    help="translate the Act/Fact column to English (needs: pip install deep-translator; "
                         "sends the public result text to Google Translate)")
    ap.add_argument("--browser", choices=["chromium", "chrome", "msedge", "firefox"], default="chromium",
                    help="browser to drive: bundled chromium (default), installed Google Chrome, installed "
                         "Microsoft Edge, or Playwright's bundled Firefox (run: python -m playwright install firefox)")
    ap.add_argument("--keep-portuguese", action="store_true",
                    help="do not click 'English Version' after opening the page (default: switch to English first)")
    ap.add_argument("--manual-search", action="store_true",
                    help="do not click Search automatically after you solve the obstacles; click it yourself")
    ap.add_argument("--timeout", type=int, default=300,
                    help="max seconds to wait for you to solve the obstacles (default 300; 0 = no limit). "
                         "It is only a maximum: scraping starts as soon as the results grid appears.")
    return ap.parse_args()


def pause_before_click(page: Page) -> None:
    page.wait_for_timeout(random.uniform(*CLICK_DELAY_RANGE_S) * 1000)


def fmt(d: date) -> str:
    return d.strftime("%d/%m/%Y")


def type_masked_date(page: Page, selector: str, value: str) -> None:
    """The date boxes use a jQuery input mask (99/99/9999): type digits only."""
    box = page.locator(selector)
    pause_before_click(page)
    box.click()
    box.press("Control+A")
    box.press("Delete")
    box.press_sequentially(value.replace("/", ""), delay=40)


def switch_to_english(page: Page) -> None:
    """Click the site's 'English Version' link (an ASP.NET postback) so labels, buttons and the
    reobstacles widget are shown in English. District names and the result rows themselves stay Portuguese."""
    link = page.locator('a[href*="en-us"]')
    if link.count() == 0:
        print("English Version link not found (page may already be in English).")
        return
    pause_before_click(page)
    with page.expect_navigation(wait_until="domcontentloaded"):
        link.first.click()
    page.wait_for_selector(P + "btSearch")
    print(f"Switched to English version (search button now reads '{page.get_attribute(P + 'btSearch', 'value')}').")


def fill_form(page: Page, a: argparse.Namespace) -> None:
    # District first: changing it triggers a postback that reloads the page.
    if a.district:
        page.select_option(P + "comboDadosPubDistrito", label=a.district)
        page.wait_for_load_state("networkidle")

    if a.nipc:
        page.fill(P + "txtDadosPubNif", a.nipc)
    if a.entity:
        page.fill(P + "txtDadosPubEntidade", a.entity)

    d_to = a.date_to or fmt(date.today())
    d_from = a.date_from or fmt(date.today() - timedelta(days=a.days))
    type_masked_date(page, P + "txtDataInit", d_from)
    type_masked_date(page, P + "txtDataFim", d_to)

    pause_before_click(page)
    page.check(f'input[name$="rblTipoPub"][value="{PUB_TYPES[a.type]}"]')
    print(f"Form pre-filled: {d_from} -> {d_to}, type={a.type}"
          + (f", NIPC={a.nipc}" if a.nipc else "")
          + (f", entity={a.entity}" if a.entity else "")
          + (f", district={a.district}" if a.district else ""))


TOKEN_JS = """() => { const t = document.querySelector('textarea[name="g-recaptcha-response"]');
                      return t ? t.value : ""; }"""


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


def diagnose_no_results(page: Page, out_dir: Path, auto_search: bool) -> None:
    """The page reloaded (search submitted) but there is no results grid: print every message the page
    shows, what it now holds in the form fields, whether the captcha token was reset, and save a screenshot."""
    try:
        info = page.evaluate(DIAG_JS)
        shot = out_dir / "debug_after_search.png"
        page.screenshot(path=str(shot), full_page=True)
    except PWError as e:
        print(f"[diagnostic] could not inspect the page: {type(e).__name__}")
        return
    print(f"\n[diagnostic] The page reloaded {DIAG_AFTER_S:g}s ago but shows no results grid.")
    print(f"  url: {info.get('url')}")
    print(f"  form values the page now holds: {info.get('form')}")
    print(f"  captcha token present: {bool(info.get('captchaTokenLength'))} "
          "(empty = the widget was reset, e.g. the server did not accept the previous token)")
    msgs = info.get("messages") or []
    if msgs:
        print("  messages shown on the page:")
        for m in msgs:
            print(f"    - {m}")
    else:
        print("  no message / validation text found on the page.")
    print(f"  screenshot: {shot}")
    print("  -> solve the captcha again to retry" + ("" if auto_search else " and press Search") + ".\n")


def click_search(page: Page) -> None:
    """Click the search button (id ...btSearch; its label is 'Search' in English, 'Pesquisar' in
    Portuguese). Scrolls it into view first; if a normal click fails (overlay of the closing
    challenge, not interactable, timeout...), falls back to a JavaScript click."""
    btn = page.locator(P + "btSearch")
    print(f"Clicking '{btn.get_attribute('value')}'...")
    btn.scroll_into_view_if_needed()
    pause_before_click(page)
    try:
        btn.click(timeout=5_000)
    except PWError as e:
        print(f"  normal click failed ({type(e).__name__}); retrying with a JavaScript click.")
        btn.evaluate("el => el.click()")


def wait_until_closed(page: Page) -> None:
    """Keep the browser open for you. Returns when you close the browser window or press Enter in this terminal."""
    done = threading.Event()

    def wait_for_enter() -> None:
        try:
            input()
            done.set()
        except EOFError:  # no terminal attached: rely on the window being closed
            pass

    threading.Thread(target=wait_for_enter, daemon=True).start()
    print("Close the browser window, or press Enter here, to exit.")
    while not done.is_set() and not page.is_closed():
        try:
            page.wait_for_timeout(1000)
        except PWError:
            return


def wait_for_results(page: Page, timeout_s: int, auto_search: bool, out_dir: Path) -> bool:
    """Detect the results grid. The captcha is solved, and Search pressed, by YOU in the browser window (the
    automatic click is off unless AUTO_CLICK_SEARCH is True). If the page reloads without showing a results grid
    (the site rejected the search), prints a diagnostic of what the page says.
    Returns True as soon as the grid appears; False on timeout or if the window was closed."""
    deadline = time.monotonic() + timeout_s if timeout_s else None
    clicked = False
    started = False          # becomes True after the first poll; a missing page marker afterwards = reload
    reloaded_at: float | None = None
    while True:
        try:
            if page.locator(P + "gvSearchResult tr td").count() > 0:
                return True
            # window.__mjSeen survives only until the page reloads (the search is an ASP.NET postback)
            if not page.evaluate("() => { const s = window.__mjSeen; window.__mjSeen = true; return !!s; }") and started:
                reloaded_at, clicked = time.monotonic(), False  # allow a new attempt after re-solving
            started = True
            if reloaded_at and time.monotonic() - reloaded_at > DIAG_AFTER_S:
                reloaded_at = None
                diagnose_no_results(page, out_dir, auto_search)
                continue
            if AUTO_CLICK_SEARCH and auto_search and not clicked and page.evaluate(TOKEN_JS):
                print("Captcha solved -> clicking Search after a short pause...")
                click_search(page)
                clicked = True
            if deadline and time.monotonic() > deadline:
                return False
            page.wait_for_timeout(500)
        except PWError as e:
            if page.is_closed():
                print("The browser window was closed before the search finished.")
                return False
            # page is mid-reload (ASP.NET postback): try again, but say why if it keeps happening
            if auto_search and not clicked:
                print(f"  (waiting: {type(e).__name__}: {str(e).splitlines()[0][:100]})")
            page.wait_for_timeout(500)


def read_rows(page: Page) -> list[list[str]]:
    """Data rows of the results grid: <tr> with 5+ direct <td> cells (Date, NIF/NIPC, Entity,
    Municipality, Act/Fact, then the Content/Document link cells, which are ignored). Header rows use
    <th> and the pager row is a single colspan cell, so neither matches."""
    return page.eval_on_selector_all(
        P + "gvSearchResult tr",
        """trs => trs
            .filter(tr => tr.querySelectorAll(':scope > td').length >= 5)
            .map(tr => Array.from(tr.querySelectorAll(':scope > td')).slice(0, 5)
                .map(td => td.innerText.replace(/\\s+/g, ' ').trim()))""",
    )


def go_next_page(page: Page, previous_first_row: list[str]) -> bool:
    """Click the 'Next >' pager link (language-independent: its postback argument is 'Page$Next').
    Returns False when there is none."""
    nxt = page.locator(P + 'gvSearchResult a[href*="Page$Next"]')
    if nxt.count() == 0:
        return False
    pause_before_click(page)
    nxt.first.click()
    page.wait_for_load_state("networkidle")
    rows = read_rows(page)
    # Guard against an endless loop if the grid did not actually advance.
    return bool(rows) and rows[0] != previous_first_row


def maybe_translate(rows: list[dict], enabled: bool) -> None:
    if not enabled:
        return
    try:
        from deep_translator import GoogleTranslator
    except ImportError:
        print("deep-translator not installed -> skipping translation (pip install deep-translator)")
        return
    tr = GoogleTranslator(source="pt", target="en")
    cache: dict[str, str] = {}
    for r in rows:
        src = r["Act/Fact"]
        if src not in cache:
            try:
                cache[src] = tr.translate(src) if src else ""
            except Exception as e:  # network/rate limit: keep original text
                print(f"  translate failed for {src!r}: {e}")
                cache[src] = src
        r["Act/Fact (EN)"] = cache[src]


def main() -> int:
    a = parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as pw:
        # Must be visible so you can solve the obstacles. "chromium" = Playwright's bundled build;
        # "chrome"/"msedge" = the browser installed on this machine (fresh temporary profile).
        # "firefox" = Playwright's own patched Firefox build (it cannot drive an installed Firefox).
        try:
            if a.browser == "firefox":
                browser = pw.firefox.launch(headless=False)
            else:
                channel = None if a.browser == "chromium" else a.browser
                browser = pw.chromium.launch(headless=False, channel=channel)
        except Exception as e:
            print(f"Could not launch '{a.browser}': {str(e).splitlines()[0]}")
            print("Is it installed? Try --browser chromium (bundled) instead"
                  + (", or run: python -m playwright install firefox" if a.browser == "firefox" else "."))
            return 2
        page = browser.new_context(locale="pt-PT", accept_downloads=True).new_page()
        # JavaScript alert()/confirm() boxes would otherwise be dismissed silently: show what they said.
        page.on("dialog", lambda d: (print(f"[dialog] {d.type}: {d.message}"), d.dismiss()))
        page.goto(URL, wait_until="domcontentloaded")
        if not a.keep_portuguese:
            switch_to_english(page)
        fill_form(page, a)

        print("\n>>> In the browser window: solve the captcha, then press the Search button yourself.")
        print(">>> The script does NOT click Search; it only detects the results grid.")
        print(f">>> Waiting {'with no limit' if not a.timeout else f'up to {a.timeout}s'} for the results grid...\n")
        if not wait_for_results(page, a.timeout, auto_search=not a.manual_search, out_dir=out):
            print("No results grid appeared (captcha not solved / Search not pressed in time, or the search returned nothing).")
            try:
                browser.close()
            except PWError:
                pass
            return 1
        print("Results grid detected.")

        all_rows: list[list[str]] = []
        for n in range(1, MAX_PAGES + 1):
            rows = read_rows(page)
            if n == 1 and not rows:
                # Grid is present but no 5-cell data rows were recognised: save it for inspection.
                html = page.locator(P + "gvSearchResult").evaluate("e => e.outerHTML")
                (out / "debug_grid.html").write_text(html, encoding="utf-8")
                page.screenshot(path=str(out / "debug_results.png"), full_page=True)
                print("  0 data rows recognised -> saved output/debug_grid.html and output/debug_results.png "
                      "(search may have had no results, or the grid layout differs from what the parser expects)")
            all_rows.extend(rows)
            print(f"  page {n}: {len(rows)} rows (total {len(all_rows)})")
            if not rows or not go_next_page(page, rows[0]):
                break
        browser.close()

    # De-duplicate while keeping order, then build dicts with English headers.
    seen, records = set(), []
    for r in all_rows:
        key = tuple(r)
        if key in seen:
            continue
        seen.add(key)
        records.append(dict(zip(HEADERS_EN, r)))

    maybe_translate(records, a.translate)

    stamp = date.today().strftime("%Y%m%d")
    csv_path, json_path = out / f"publications_{stamp}.csv", out / f"publications_{stamp}.json"
    fields = list(records[0].keys()) if records else HEADERS_EN
    with csv_path.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(records)
    json_path.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"\n{len(records)} unique publications saved:\n  {csv_path}\n  {json_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

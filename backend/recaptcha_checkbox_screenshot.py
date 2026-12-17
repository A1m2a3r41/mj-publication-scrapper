"""
Screenshot-based click on the reCAPTCHA v2 checkbox section of
https://recaptcha-demo.appspot.com/recaptcha-v2-checkbox-explicit.php

Idea: the script never looks inside the reCAPTCHA iframe to decide WHERE to click. It
  1. takes a screenshot of the page,
  2. finds the checkbox in the image (template matching, or a shape heuristic when no template exists),
  3. converts the pixel position to viewport coordinates (devicePixelRatio) and clicks there,
  4. takes another screenshot and checks (by the green tick) whether the checkbox became checked.

It only clicks the checkbox. If Google then shows an image challenge, you solve it yourself in the open window.

Usage
    python recaptcha_checkbox_screenshot.py                  # heuristic detection (no template needed)
    python recaptcha_checkbox_screenshot.py --calibrate      # save a template of the checkbox from this machine
    python recaptcha_checkbox_screenshot.py --browser edge
Debug images (page, match overlay, after-click) go to backend/output/recaptcha_shots/.

Needs: pip install selenium opencv-python-headless numpy
"""
from __future__ import annotations

import argparse
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
from selenium import webdriver
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.actions import interaction
from selenium.webdriver.common.actions.action_builder import ActionBuilder
from selenium.webdriver.common.actions.pointer_input import PointerInput
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver

URL = "https://recaptcha-demo.appspot.com/recaptcha-v2-checkbox-explicit.php"
HERE = Path(__file__).resolve().parent
SHOT_DIR = HERE / "output" / "recaptcha_shots"
TEMPLATE_PATH = HERE / "ui_data" / "recaptcha_checkbox_template.png"


@dataclass
class Match:
    cx: float  # centre, in screenshot pixels
    cy: float
    w: int
    h: int
    score: float
    method: str


# ----------------------------------------------------------------------------- browser
def make_driver(browser: str) -> WebDriver:
    if browser == "edge":
        opts = webdriver.EdgeOptions()
        opts.add_argument("--window-size=1280,900")
        return webdriver.Edge(options=opts)
    if browser == "firefox":
        opts = webdriver.FirefoxOptions()
        opts.add_argument("--width=1280")
        opts.add_argument("--height=900")
        return webdriver.Firefox(options=opts)
    opts = webdriver.ChromeOptions()
    opts.add_argument("--window-size=1280,900")
    opts.add_experimental_option("excludeSwitches", ["enable-logging"])
    return webdriver.Chrome(options=opts)


def screenshot(driver: WebDriver) -> np.ndarray:
    """Viewport screenshot as a BGR image."""
    png = driver.get_screenshot_as_png()
    return cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)


def wait_for_widget(driver: WebDriver, timeout: float = 20) -> None:
    """Wait until the reCAPTCHA iframe has painted (we only wait for pixels, not for a selector to click)."""
    end = time.time() + timeout
    while time.time() < end:
        if driver.find_elements(By.CSS_SELECTOR, "iframe[src*='recaptcha/api2/anchor']"):
            time.sleep(1.5)  # let the checkbox render
            return
        time.sleep(0.3)
    raise TimeoutError("reCAPTCHA widget did not appear")


# ----------------------------------------------------------------------------- detection
def find_by_template(img: np.ndarray, template: np.ndarray) -> Match | None:
    """Multi-scale template matching (handles zoom / high-DPI screens)."""
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    t0 = cv2.cvtColor(template, cv2.COLOR_BGR2GRAY)
    best: Match | None = None
    for scale in np.linspace(0.6, 2.0, 29):
        t = cv2.resize(t0, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        if t.shape[0] >= g.shape[0] or t.shape[1] >= g.shape[1] or min(t.shape) < 12:
            continue
        res = cv2.matchTemplate(g, t, cv2.TM_CCOEFF_NORMED)
        _, score, _, loc = cv2.minMaxLoc(res)
        if best is None or score > best.score:
            h, w = t.shape
            best = Match(loc[0] + w / 2, loc[1] + h / 2, w, h, float(score), "template")
    return best if best and best.score >= 0.75 else None


def find_by_shape(img: np.ndarray) -> Match | None:
    """
    No template: look for the checkbox's look. It is a ~24-30 px square with a dark-grey (~#454545, 2 px) border and a white
    inside, sitting at the left of the grey-bordered widget box (the widget is ~ 300x74 and lies in a white card).
    """
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(gray, 40, 120)
    edges = cv2.dilate(edges, np.ones((2, 2), np.uint8))
    contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    dpr_guess = img.shape[1] / 1280.0 if img.shape[1] >= 1280 else 1.0
    candidates: list[Match] = []
    for c in contours:
        x, y, w, h = cv2.boundingRect(c)
        if not (0.85 <= w / h <= 1.18):
            continue
        # checkbox is 24 css px (28 incl. border); allow some zoom
        if not (20 * dpr_guess * 0.8 <= w <= 34 * dpr_guess * 1.6):
            continue
        inner = gray[y + 4 : y + h - 4, x + 4 : x + w - 4]
        # border rows (a few px band, edges are dilated): must contain the dark-grey frame line
        border = np.concatenate([gray[y : y + 4, x : x + w].min(axis=0), gray[y + h - 4 : y + h, x : x + w].min(axis=0)])
        if inner.size == 0 or inner.mean() < 235 or inner.std() > 12:
            continue  # inside must be plain white
        if not (20 <= np.median(border) <= 160):
            continue  # frame line must be dark grey
        # the neighbourhood to its right is the "I'm not a robot" label: text => some dark pixels
        label = gray[y : y + h, x + w + 6 : x + w + int(w * 4)]
        dark = float((label < 120).mean()) if label.size else 0.0
        # score: prefer a squarer, whiter box with a text label next to it
        score = 1.0 - abs(1 - w / h) + min(dark * 5, 1.0)
        candidates.append(Match(x + w / 2, y + h / 2, w, h, score, "shape"))
    if not candidates:
        return None
    return max(candidates, key=lambda m: m.score)


def locate_checkbox(img: np.ndarray) -> Match | None:
    if TEMPLATE_PATH.exists():
        template = cv2.imread(str(TEMPLATE_PATH))
        if template is not None:
            m = find_by_template(img, template)
            if m:
                return m
            print("  template did not match, falling back to shape detection")
    return find_by_shape(img)


def save_overlay(img: np.ndarray, m: Match, path: Path) -> None:
    out = img.copy()
    x1, y1 = int(m.cx - m.w / 2), int(m.cy - m.h / 2)
    cv2.rectangle(out, (x1, y1), (x1 + m.w, y1 + m.h), (0, 0, 255), 2)
    cv2.circle(out, (int(m.cx), int(m.cy)), 3, (0, 0, 255), -1)
    cv2.imwrite(str(path), out)


# ----------------------------------------------------------------------------- action
def click_viewport(driver: WebDriver, x: float, y: float) -> None:
    """Click at viewport coordinates (CSS px) with a real pointer event, a little human-like motion."""
    mouse = PointerInput(interaction.POINTER_MOUSE, "mouse")
    actions = ActionBuilder(driver, mouse=mouse)
    px = actions.pointer_action
    px.move_to_location(max(x - 60, 1), max(y - 30, 1))
    px.pause(0.15)
    px.move_to_location(x, y)
    px.pause(0.12)
    px.click()
    actions.perform()


def looks_checked(img: np.ndarray, m: Match) -> bool:
    """After a successful click the box shows a green tick (#009e55-ish)."""
    x1, y1 = int(m.cx - m.w / 2), int(m.cy - m.h / 2)
    crop = img[max(y1, 0) : y1 + m.h, max(x1, 0) : x1 + m.w]
    if crop.size == 0:
        return False
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    green = cv2.inRange(hsv, (50, 80, 80), (85, 255, 255))
    return float((green > 0).mean()) > 0.04


def calibrate(driver: WebDriver) -> None:
    """Crop the checkbox from a real screenshot, using the iframe's position only to cut the template."""
    frame = driver.find_element(By.CSS_SELECTOR, "iframe[src*='recaptcha/api2/anchor']")
    img = screenshot(driver)
    dpr = driver.execute_script("return window.devicePixelRatio") or 1
    r = frame.rect
    # the checkbox sits at about (12..40, 21..49) css px inside the 304x78 anchor iframe
    x1, y1 = int((r["x"] + 11) * dpr), int((r["y"] + 20) * dpr)
    x2, y2 = int((r["x"] + 41) * dpr), int((r["y"] + 50) * dpr)
    tpl = img[y1:y2, x1:x2]
    TEMPLATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(TEMPLATE_PATH), tpl)
    print(f"Template saved: {TEMPLATE_PATH} ({tpl.shape[1]}x{tpl.shape[0]} px)")


# ----------------------------------------------------------------------------- main
def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--browser", choices=["chrome", "edge", "firefox"], default="chrome")
    ap.add_argument("--calibrate", action="store_true", help="save a checkbox template cropped from this machine's screen")
    ap.add_argument("--url", default=URL)
    ap.add_argument("--keep-open", type=int, default=15, help="seconds to keep the browser open after the click")
    args = ap.parse_args()

    SHOT_DIR.mkdir(parents=True, exist_ok=True)
    driver = make_driver(args.browser)
    try:
        driver.get(args.url)
        wait_for_widget(driver)

        if args.calibrate:
            calibrate(driver)

        img = screenshot(driver)
        cv2.imwrite(str(SHOT_DIR / "1_page.png"), img)

        m = locate_checkbox(img)
        if m is None:
            print("Checkbox not found in the screenshot (see 1_page.png).")
            return 1

        # screenshot pixels -> CSS pixels (differs on high-DPI / scaled displays)
        scale = img.shape[1] / driver.execute_script("return window.innerWidth")
        x, y = m.cx / scale, m.cy / scale
        print(f"Found by {m.method} (score {m.score:.2f}) at screenshot px ({m.cx:.0f},{m.cy:.0f}) "
              f"-> viewport ({x:.0f},{y:.0f}), scale {scale:.2f}")
        save_overlay(img, m, SHOT_DIR / "2_match.png")

        click_viewport(driver, x, y)
        time.sleep(2.5)

        after = screenshot(driver)
        cv2.imwrite(str(SHOT_DIR / "3_after.png"), after)
        if looks_checked(after, m):
            print("Checkbox is ticked.")
        else:
            print("No tick visible: an image challenge probably opened (solve it in the window) - see 3_after.png.")

        if args.keep_open > 0:
            print(f"Keeping the browser open for {args.keep_open}s...")
            time.sleep(args.keep_open)
        return 0
    finally:
        driver.quit()


if __name__ == "__main__":
    sys.exit(main())

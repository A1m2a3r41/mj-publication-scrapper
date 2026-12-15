"""Choices offered by the form, all taken from the scraper (or the site's own lists, as the scraper uses them)."""
from __future__ import annotations

from mj_ui.bridge import (BROWSERS, DISTRICTS, LANGUAGES, MAX_WINDOW_DAYS, PUB_TYPES, SITE_RESULT_LIMIT,
                          default_browser, detect_profiles, pub_type_label)

from .schemas import PERIODS

# Short names for the category picker; the value sent is always the scraper's own --type key.
_SHORT = {
    "all": "All categories",
    "commercial": "Commercial companies",
    "other": "Other publications",
    "associations": "Associations and foundations",
    "solidarity": "Social solidarity institutions",
    "parents": "Parents' associations",
    "foundations": "Foundation notifications",
}


def categories() -> list[dict]:
    return [{"value": key, "label": _SHORT.get(key, pub_type_label(key)), "description": pub_type_label(key)}
            for key in PUB_TYPES]


def meta() -> dict:
    profiles = {b: [{"value": v, "label": f"{d} ({v})" if d and d != v else v} for v, d in detect_profiles(b)]
                for b in BROWSERS}
    return {
        "periods": [{"value": k, "label": v[2]} for k, v in PERIODS.items()],
        "categories": categories(),
        "districts": DISTRICTS,
        "geography": {
            # What the site's search form can filter on (and so what the scraper can send).
            "district": True,
            # The search form has no municipality field. The municipality ('Concelho') is printed inside each
            # publication's text, so it is offered as a filter on the extracted records instead.
            "municipality": "post-extraction",
        },
        "browsers": [{"value": k, "label": v} for k, v in BROWSERS.items()],
        "languages": [{"value": k, "label": "English" if k == "en" else "Portuguese", "description": v}
                      for k, v in LANGUAGES.items()],
        "profiles": profiles,
        "default_browser": default_browser(),
        "max_window_days": MAX_WINDOW_DAYS,
        "site_result_limit": SITE_RESULT_LIMIT,
    }

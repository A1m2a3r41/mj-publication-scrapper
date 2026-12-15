"""Request bodies. A job request is turned into mj_ui.bridge.JobConfig, which builds the scraper's command line,
validates it and computes the search windows exactly as mj_search_selenium.py does."""
from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

from mj_ui.bridge import MAX_WINDOW_DAYS, JobConfig

PERIODS = {  # UI preset -> how the scraper is asked for it
    # the scraper's --days N covers today and the N days before it (N+1 days), so "last 7 days" is --days 6
    "7d": ("days", 6, "Last 7 days"),
    "30d": ("days", 29, "Last 30 days"),
    "6m": ("preset", "6m", "Last 6 months"),
    "1y": ("preset", "1y", "Last 1 year"),
    "custom": ("custom", None, "Custom date range"),
}


class JobRequest(BaseModel):
    period: Literal["7d", "30d", "6m", "1y", "custom"] = "30d"
    date_from: date | None = None
    date_to: date | None = None
    pub_type: str = "all"
    district: str = ""
    nipc: str = Field("", max_length=15)
    entity: str = Field("", max_length=200)
    language: Literal["en", "pt"] = "en"
    browser: Literal["chrome", "edge", "firefox"] = "chrome"
    profile: str = Field("", max_length=500)
    output_format: Literal["csv", "json", "both"] = "both"
    translate: bool = False            # English copy of the results (translate_output.py, offline glossary)
    translate_content: bool = False    # ... including the publication text (Google Translate)
    window_days: int = Field(MAX_WINDOW_DAYS, ge=1, le=MAX_WINDOW_DAYS)
    captcha_timeout: int = Field(0, ge=0, le=24 * 3600)  # 0 = wait as long as needed
    client_request_id: str | None = Field(None, max_length=100)  # idempotency key: a resent request is not a 2nd job

    def to_config(self, out_dir: str = "output") -> JobConfig:
        mode, value, _ = PERIODS[self.period]
        cfg = JobConfig(pub_type=self.pub_type, district=self.district, nipc=self.nipc.strip(),
                        entity=self.entity.strip(), browser=self.browser, profile=self.profile.strip(),
                        language=self.language, out_dir=out_dir, window_days=self.window_days,
                        timeout=self.captcha_timeout, post_translate=self.translate or self.translate_content,
                        post_translate_content=self.translate_content)
        if mode == "custom":
            cfg.period_mode = "custom"
            cfg.date_from = self.date_from.isoformat() if self.date_from else ""
            cfg.date_to = self.date_to.isoformat() if self.date_to else ""
        elif mode == "days":
            cfg.period_mode, cfg.days = "days", int(value)
        else:
            cfg.period_mode, cfg.period_spec = "preset", str(value)
        return cfg

    def period_label(self) -> str:
        return PERIODS[self.period][2]


class SettingsUpdate(BaseModel):
    browser: Literal["chrome", "edge", "firefox"] | None = None
    profile: str | None = Field(None, max_length=500)
    language: Literal["en", "pt"] | None = None
    output_format: Literal["csv", "json", "both"] | None = None
    translate: bool | None = None
    translate_content: bool | None = None

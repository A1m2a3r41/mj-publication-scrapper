"""New scraping job: a form that maps one-to-one onto mj_search_selenium.py's command-line arguments."""
from __future__ import annotations

import os
from datetime import date, timedelta

from PySide6.QtCore import QDate, Qt, Signal
from PySide6.QtWidgets import (QBoxLayout, QButtonGroup, QCheckBox, QComboBox, QDateEdit, QFileDialog, QFormLayout,
                               QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QRadioButton, QScrollArea,
                               QSizePolicy, QSpinBox, QVBoxLayout, QWidget)

from ..bridge import (BROWSERS, DISTRICTS, LANGUAGES, MAX_WINDOW_DAYS, PERIOD_PRESETS, PROJECT_DIR, PUB_TYPES,
                      SHOW_CLI, JobConfig, detect_profiles, fmt_long, pub_type_label, resolve_out_dir)
from ..controller import JobController
from ..store import Store
from ..widgets import Card, Collapsible, Page, button, human_duration, muted

NARROW_PX = 1000  # below this width the summary moves under the form


def _row(*widgets, stretch_last: bool = False) -> QHBoxLayout:
    h = QHBoxLayout()
    h.setSpacing(10)
    for w in widgets:
        h.addWidget(w)
    if not stretch_last:
        h.addStretch(1)
    return h


class NewJobPage(Page):
    start_requested = Signal(object)  # JobConfig

    def __init__(self, store: Store, controller: JobController) -> None:
        super().__init__("New scraping job",
                         "Configure a search of publicacoes.mj.pt. Every option maps to an argument of "
                         "mj_search_selenium.py." if SHOW_CLI else
                         "Choose what to search for on publicacoes.mj.pt, then press Start scraping.")
        self.store, self.controller = store, controller
        self._loading = False

        self.columns = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.columns.setSpacing(18)
        self.body.addLayout(self.columns, 1)

        # ---- left: the form (scrolls) -------------------------------------------------------------------
        form_area = QScrollArea()
        form_area.setWidgetResizable(True)
        form_area.setFrameShape(QFrame.Shape.NoFrame)
        form = QWidget()
        form.setObjectName("ScrollBody")
        self.form_lay = QVBoxLayout(form)
        self.form_lay.setContentsMargins(0, 0, 6, 0)
        self.form_lay.setSpacing(16)
        form_area.setWidget(form)
        self.form_area = form_area

        self._build_period()
        self._build_type()
        self._build_geo()
        self._build_browser()
        self._build_output()
        self.form_lay.addStretch(1)

        # ---- right: the sticky summary (its own scroll area, so wrapped text gets its full height) --------
        self.summary_card = self._build_summary()
        self.summary = QScrollArea()
        self.summary.setWidgetResizable(True)
        self.summary.setFrameShape(QFrame.Shape.NoFrame)
        self.summary.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        holder = QWidget()
        holder.setObjectName("ScrollBody")
        self.summary_lay = QVBoxLayout(holder)
        self.summary_lay.setContentsMargins(0, 0, 0, 0)
        self.summary_lay.addWidget(self.summary_card)
        self.summary_lay.addStretch(1)
        self.summary.setWidget(holder)
        # Width is shared strictly 65/35 (the columns' own size hints are ignored, else long summary text wins).
        for w, min_w in ((form_area, 440), (self.summary, 300)):
            sp = w.sizePolicy()
            sp.setHorizontalPolicy(QSizePolicy.Policy.Ignored)
            w.setSizePolicy(sp)
            w.setMinimumWidth(min_w)
        self.columns.addWidget(form_area, 65)
        self.columns.addWidget(self.summary, 35)

        self.load_defaults()
        controller.job_started.connect(lambda *_: self.refresh())
        controller.job_finished.connect(lambda *_: self.refresh())

    # ------------------------------------------------------------------------------------------- sections
    def _build_period(self) -> None:
        card = Card("Time period", "The period is split into search windows of up to "
                                   f"{MAX_WINDOW_DAYS} days; each window needs one CAPTCHA solve.")
        self.period_group = QButtonGroup(self)
        grid = QGridLayout()
        grid.setHorizontalSpacing(24)
        grid.setVerticalSpacing(6)
        def opt(label: str, flag: str) -> str:
            return f"{label}   ({flag})" if SHOW_CLI else label
        options = [(f"preset:{spec}", opt(label, f"--period {spec}")) for spec, label in PERIOD_PRESETS]
        options += [("custom", opt("Custom date range", "--from / --to")), ("days", opt("Last N days", "--days N"))]
        self.period_radios: dict[str, QRadioButton] = {}
        for i, (key, text) in enumerate(options):
            rb = QRadioButton(text)
            rb.setProperty("key", key)
            self.period_group.addButton(rb, i)
            self.period_radios[key] = rb
            grid.addWidget(rb, i // 2, i % 2)
        card.body.addLayout(grid)

        self.date_from = QDateEdit(calendarPopup=True)
        self.date_to = QDateEdit(calendarPopup=True)
        for d, name in ((self.date_from, "Start date"), (self.date_to, "End date")):
            d.setDisplayFormat("dd/MM/yyyy")
            d.setMaximumDate(QDate.currentDate())
            d.setAccessibleName(name)
            d.setMinimumWidth(130)
        today = date.today()
        self.date_to.setDate(QDate(today.year, today.month, today.day))
        start = today - timedelta(days=30)
        self.date_from.setDate(QDate(start.year, start.month, start.day))
        self.custom_row = QWidget()
        cr = _row(QLabel("From"), self.date_from, QLabel("To"), self.date_to)
        cr.setContentsMargins(0, 0, 0, 0)
        self.custom_row.setLayout(cr)
        card.add(self.custom_row)

        self.days = QSpinBox()
        self.days.setRange(1, 3650)
        self.days.setValue(7)
        self.days.setSuffix(" days")
        self.days.setAccessibleName("Number of days to look back")
        self.days_row = QWidget()
        dr = _row(QLabel("Look back"), self.days)
        dr.setContentsMargins(0, 0, 0, 0)
        self.days_row.setLayout(dr)
        card.add(self.days_row)

        self.period_group.buttonToggled.connect(self._on_change)
        for w in (self.date_from, self.date_to):
            w.dateChanged.connect(self._on_change)
        self.days.valueChanged.connect(self._on_change)
        self.form_lay.addWidget(card)

    def _build_type(self) -> None:
        card = Card("Publication type", "Values accepted by the scraper's --type option." if SHOW_CLI else
                    "Which kind of publication to search for.")
        self.pub_type = QComboBox()
        self.pub_type.setAccessibleName("Publication type")
        for key in PUB_TYPES:
            self.pub_type.addItem(pub_type_label(key), key)
        self.pub_type.currentIndexChanged.connect(self._on_change)
        card.add(self.pub_type)
        self.form_lay.addWidget(card)

    def _build_geo(self) -> None:
        card = Card("Geographic area and filters",
                    "The site filters by district (--district). Municipality is not a search option of the "
                    "scraper, so it is not offered here." if SHOW_CLI else
                    "Optional. Leave these empty to include all of Portugal and every entity.")
        f = QFormLayout()
        f.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)
        f.setHorizontalSpacing(16)
        self.district = QComboBox()
        self.district.setAccessibleName("District")
        self.district.addItem("All districts (no filter)", "")
        for d in DISTRICTS:
            self.district.addItem(d, d)
        self.nipc = QLineEdit()
        self.nipc.setPlaceholderText("Optional, digits only")
        self.nipc.setAccessibleName("NIF or NIPC")
        self.nipc.setMaxLength(15)
        self.entity = QLineEdit()
        self.entity.setPlaceholderText("Optional, part of the entity name")
        self.entity.setAccessibleName("Entity name")
        f.addRow("District", self.district)
        f.addRow("NIF/NIPC", self.nipc)
        f.addRow("Entity name", self.entity)
        card.body.addLayout(f)
        self.district.currentIndexChanged.connect(self._on_change)
        self.nipc.textChanged.connect(self._on_change)
        self.entity.textChanged.connect(self._on_change)
        self.form_lay.addWidget(card)

    def _build_browser(self) -> None:
        card = Card("Browser", "Selenium opens a visible browser window, where you solve the CAPTCHA." if SHOW_CLI
                    else "A browser window opens on the site, where you solve the CAPTCHA.")
        f = QFormLayout()
        f.setHorizontalSpacing(16)
        self.browser = QComboBox()
        self.browser.setAccessibleName("Browser")
        for key, label in BROWSERS.items():
            self.browser.addItem(label, key)
        self.profile = QComboBox()
        self.profile.setEditable(True)
        self.profile.setAccessibleName("Browser profile")
        self.profile.lineEdit().setPlaceholderText("None: start with a clean browser")
        self.profile_hint = muted()
        self.language = QComboBox()
        self.language.setAccessibleName("Site language")
        for key, label in LANGUAGES.items():
            self.language.addItem(label, key)
        prof = QVBoxLayout()
        prof.setSpacing(4)
        prof.addWidget(self.profile)
        prof.addWidget(self.profile_hint)
        f.addRow("Browser", self.browser)
        f.addRow("Profile", prof)
        f.addRow("Site language", self.language)
        card.body.addLayout(f)
        self.browser.currentIndexChanged.connect(self._on_browser_changed)
        self.profile.currentTextChanged.connect(self._on_change)
        self.language.currentIndexChanged.connect(self._on_change)
        self.form_lay.addWidget(card)

    def _build_output(self) -> None:
        card = Card("Output")
        f = QFormLayout()
        f.setHorizontalSpacing(16)
        self.out_dir = QLineEdit()
        self.out_dir.setAccessibleName("Output folder")
        browse = button("Browse...")
        browse.clicked.connect(self._browse_out)
        out_row = QHBoxLayout()
        out_row.addWidget(self.out_dir, 1)
        out_row.addWidget(browse)
        f.addRow("Folder", out_row)
        fmt_label = QLabel("CSV + JSON")
        fmt_label.setObjectName("SummaryValue")
        fmt = QVBoxLayout()
        fmt.setSpacing(2)
        fmt.addWidget(fmt_label)
        fmt.addWidget(muted("The scraper always writes both files and saves each record as soon as it is "
                            "extracted, so a stopped run keeps its data."))
        f.addRow("Format", fmt)
        card.body.addLayout(f)

        self.post_translate = QCheckBox("Create an English copy when the run ends"
                                        + (" (translate_output.py)" if SHOW_CLI else ""))
        self.post_translate.setToolTip("Legal nature and publication type are translated with the built-in "
                                       "glossary (offline). Writes *_en.csv / *_en.json; originals are kept.")
        self.post_translate_content = QCheckBox("Also translate the publication content (Google Translate)")
        self.post_translate_content.setToolTip("Sends the public publication text to Google Translate.")
        card.add(self.post_translate)
        indent = QHBoxLayout()
        indent.setContentsMargins(26, 0, 0, 0)
        indent.addWidget(self.post_translate_content)
        card.body.addLayout(indent)

        adv = QWidget()
        af = QFormLayout(adv)
        af.setContentsMargins(0, 4, 0, 0)
        af.setHorizontalSpacing(16)
        self.window_days = QSpinBox()
        self.window_days.setRange(1, MAX_WINDOW_DAYS)
        self.window_days.setSuffix(" days")
        self.window_days.setAccessibleName("Days per search window")
        self.timeout = QSpinBox()
        self.timeout.setRange(0, 24 * 3600)
        self.timeout.setSingleStep(60)
        self.timeout.setSpecialValueText("No limit")
        self.timeout.setSuffix(" s")
        self.timeout.setAccessibleName("CAPTCHA wait limit in seconds")
        self.translate_inline = QCheckBox("Add English columns during the run ("
                                          + ("--translate, " if SHOW_CLI else "") + "Google Translate)")
        af.addRow("Days per window", self.window_days)
        af.addRow("", muted("Use fewer days if a window hits the site's 200-result limit."))
        af.addRow("CAPTCHA wait limit", self.timeout)
        af.addRow("", muted("When it runs out, the window's search page is reloaded and you can retry."))
        af.addRow("", self.translate_inline)
        card.add(Collapsible("Advanced options", adv))

        self.out_dir.textChanged.connect(self._on_change)
        self.post_translate.toggled.connect(self._on_change)
        self.post_translate_content.toggled.connect(self._on_change)
        self.window_days.valueChanged.connect(self._on_change)
        self.timeout.valueChanged.connect(self._on_change)
        self.translate_inline.toggled.connect(self._on_change)
        self.form_lay.addWidget(card)

    def _build_summary(self) -> Card:
        card = Card("Scraping configuration")
        self.sum_labels: dict[str, QLabel] = {}
        grid = QGridLayout()  # key above value, two items per row: wraps well in a narrow column
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(10)
        keys = ("Period", "Search windows", "Dates", "Publication type", "District", "Filters", "Browser",
                "Output", "Translation", "CAPTCHA", "Estimated duration")
        wide = {"Dates", "Publication type", "Browser", "Output", "Translation", "CAPTCHA", "Estimated duration"}
        row = col = 0
        for key in keys:
            box = QVBoxLayout()
            box.setSpacing(1)
            k = QLabel(key)
            k.setObjectName("SummaryKey")
            val = QLabel("-")
            val.setObjectName("SummaryValue")
            val.setWordWrap(True)
            val.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            val.setAccessibleDescription(key)
            box.addWidget(k)
            box.addWidget(val)
            if key in wide:
                if col:
                    row, col = row + 1, 0
                grid.addLayout(box, row, 0, 1, 2)
                row += 1
            else:
                grid.addLayout(box, row, col)
                row, col = (row, 1) if col == 0 else (row + 1, 0)
            self.sum_labels[key] = val
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        card.body.addLayout(grid)

        self.errors = QLabel()
        self.errors.setObjectName("ErrorText")
        self.errors.setWordWrap(True)
        self.errors.hide()
        card.add(self.errors)

        self.command = QLabel()
        self.command.setObjectName("Command")
        self.command.setWordWrap(True)
        self.command.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        if SHOW_CLI:
            card.add(Collapsible("Command line", self.command))

        self.start_btn = button("Start scraping", "primary", large=True)
        self.start_btn.setAccessibleName("Start scraping")
        self.start_btn.clicked.connect(self._start)
        card.add(self.start_btn)
        self.start_note = muted()
        card.add(self.start_note)
        return card

    # ----------------------------------------------------------------------------------------- behaviour
    def resizeEvent(self, e) -> None:  # noqa: N802
        """Wide: form and summary side by side (65/35). Narrow: the summary goes below the form, in the same
        scroll area, so neither gets squeezed."""
        narrow = self.width() < NARROW_PX
        if narrow != getattr(self, "_narrow", False):
            self._narrow = narrow
            if narrow:
                self.summary_lay.removeWidget(self.summary_card)
                self.form_lay.insertWidget(self.form_lay.count() - 1, self.summary_card)
            else:
                self.form_lay.removeWidget(self.summary_card)
                self.summary_lay.insertWidget(0, self.summary_card)
            self.summary.setVisible(not narrow)
        super().resizeEvent(e)

    def _browse_out(self) -> None:
        start = str(resolve_out_dir(self.out_dir.text()))
        d = QFileDialog.getExistingDirectory(self, "Output folder", start)
        if d:
            self.out_dir.setText(d)

    def _on_browser_changed(self) -> None:
        self._fill_profiles("")
        self._on_change()

    def _fill_profiles(self, keep: str) -> None:
        browser = self.browser.currentData()
        was = self._loading
        self._loading = True
        self.profile.clear()
        self.profile.addItem("")
        found = detect_profiles(browser)
        for value, name in found:
            self.profile.addItem(value)
            self.profile.setItemData(self.profile.count() - 1, name, Qt.ItemDataRole.ToolTipRole)
        self.profile.setCurrentText(keep)
        self._loading = was
        listing = ", ".join(f"{v} ({n})" if n and n != v else v for v, n in found)
        self.profile_hint.setText(
            ("Profiles found: " + listing + ". " if found else "No saved profiles found for this browser. ")
            + "A profile is copied to a temporary folder first (your real one is never changed); "
              "close that browser before starting.")

    def load_defaults(self) -> None:
        s = self.store
        self.load_config(JobConfig(browser=s.get("browser"), profile=s.get("profile"), language=s.get("language"),
                                   out_dir=s.get("out_dir")))

    def load_config(self, cfg: JobConfig) -> None:
        self._loading = True
        if cfg.period_mode == "custom":
            key = "custom"
            for edit, iso in ((self.date_from, cfg.date_from), (self.date_to, cfg.date_to)):
                try:
                    d = date.fromisoformat(iso)
                    edit.setDate(QDate(d.year, d.month, d.day))
                except (TypeError, ValueError):
                    pass
        elif cfg.period_mode == "days":
            key = "days"
            self.days.setValue(int(cfg.days))
        else:
            key = f"preset:{cfg.period_spec}"
        self.period_radios.get(key, self.period_radios["preset:1m"]).setChecked(True)
        self._select(self.pub_type, cfg.pub_type)
        self._select(self.district, cfg.district)
        self.nipc.setText(cfg.nipc)
        self.entity.setText(cfg.entity)
        self._select(self.browser, cfg.browser)
        self._fill_profiles(cfg.profile)
        self._select(self.language, cfg.language)
        self.out_dir.setText(cfg.out_dir or "output")
        self.window_days.setValue(int(cfg.window_days))
        self.timeout.setValue(int(cfg.timeout))
        self.translate_inline.setChecked(cfg.translate_inline)
        self.post_translate.setChecked(cfg.post_translate)
        self.post_translate_content.setChecked(cfg.post_translate_content)
        self._loading = False
        self.refresh()

    @staticmethod
    def _select(combo: QComboBox, data) -> None:
        i = combo.findData(data)
        combo.setCurrentIndex(i if i >= 0 else 0)

    def config(self) -> JobConfig:
        checked = self.period_group.checkedButton()
        key = checked.property("key") if checked else "preset:1m"
        cfg = JobConfig(
            pub_type=self.pub_type.currentData(),
            district=self.district.currentData() or "",
            nipc=self.nipc.text().strip(),
            entity=self.entity.text().strip(),
            browser=self.browser.currentData(),
            profile=self.profile.currentText().strip(),
            language=self.language.currentData(),
            out_dir=self.out_dir.text().strip() or "output",
            window_days=self.window_days.value(),
            timeout=self.timeout.value(),
            translate_inline=self.translate_inline.isChecked(),
            post_translate=self.post_translate.isChecked(),
            post_translate_content=self.post_translate.isChecked() and self.post_translate_content.isChecked(),
        )
        if key.startswith("preset:"):
            cfg.period_mode, cfg.period_spec = "preset", key.split(":", 1)[1]
        elif key == "custom":
            cfg.period_mode = "custom"
            cfg.date_from = self.date_from.date().toString("yyyy-MM-dd")
            cfg.date_to = self.date_to.date().toString("yyyy-MM-dd")
        else:
            cfg.period_mode, cfg.days = "days", self.days.value()
        return cfg

    def _on_change(self, *_) -> None:
        if not self._loading:
            self.refresh()

    def refresh(self) -> None:
        mode = (self.period_group.checkedButton().property("key") if self.period_group.checkedButton() else "")
        self.custom_row.setVisible(mode == "custom")
        self.days_row.setVisible(mode == "days")
        self.post_translate_content.setEnabled(self.post_translate.isChecked())

        cfg = self.config()
        L = self.sum_labels
        L["Period"].setText(cfg.period_text())
        L["Publication type"].setText(pub_type_label(cfg.pub_type))
        L["District"].setText(cfg.district or "All districts")
        filters = [f"NIF/NIPC {cfg.nipc}" if cfg.nipc else "", f"entity “{cfg.entity}”" if cfg.entity else ""]
        L["Filters"].setText(", ".join(f for f in filters if f) or "None")
        L["Browser"].setText(BROWSERS[cfg.browser] + (f" (profile {cfg.profile})" if cfg.profile else "")
                             + f", {'English' if cfg.language == 'en' else 'Portuguese'} site")
        out = resolve_out_dir(cfg.out_dir)
        try:
            shown = str(out.relative_to(PROJECT_DIR))
        except ValueError:
            shown = str(out)
        # zero-width spaces after separators let a long path wrap; the tooltip keeps the exact path
        L["Output"].setText(f"CSV + JSON in {shown}{os.sep}".replace(os.sep, os.sep + "​"))
        L["Output"].setToolTip(str(out))
        tr = []
        if cfg.translate_inline:
            tr.append("English columns during the run")
        if cfg.post_translate:
            tr.append("English copy afterwards" + (" incl. content" if cfg.post_translate_content else ""))
        L["Translation"].setText("; ".join(tr) or "None")

        errors = cfg.validate()
        try:
            start, end, windows = cfg.resolve()
            L["Dates"].setText(f"{fmt_long(start)} – {fmt_long(end)} ({(end - start).days + 1} days)")
            n = len(windows)
            L["Search windows"].setText(f"{n} window{'s' if n != 1 else ''} of up to {cfg.window_days} days")
            L["CAPTCHA"].setText(f"Manual verification required: {n} solve{'s' if n != 1 else ''} "
                                 "(one per window), in the browser")
            avg, jobs = self.store.avg_seconds_per_window()
            if avg:
                L["Estimated duration"].setText(
                    f"≈ {human_duration(avg * n)}  (average {human_duration(avg)} per window over {jobs} "
                    f"past job{'s' if jobs != 1 else ''}, including CAPTCHA time)")
            else:
                L["Estimated duration"].setText("No history yet: the estimate appears after your first job.")
            self.command.setText(cfg.display_command())
        except (ValueError, TypeError):
            for k in ("Dates", "Search windows", "CAPTCHA", "Estimated duration"):
                L[k].setText("-")
            self.command.setText("-")

        self.errors.setText("\n".join("• " + e for e in errors))
        self.errors.setVisible(bool(errors))
        busy = self.controller.running
        self.start_btn.setEnabled(not errors and not busy)
        self.start_note.setText("A job is already running. Stop it or wait for it to finish first." if busy else
                                "The browser opens and the form is pre-filled. You solve the CAPTCHA and "
                                "press Search; the app does the rest.")

    def _start(self) -> None:
        cfg = self.config()
        if cfg.validate() or self.controller.running:
            self.refresh()
            return
        self.start_requested.emit(cfg)

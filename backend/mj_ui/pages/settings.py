"""Settings: appearance, defaults for new jobs, interpreter and notifications."""
from __future__ import annotations

import sys

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QFormLayout, QHBoxLayout, QLineEdit, QSpinBox)

from ..bridge import BROWSERS, FROZEN, LANGUAGES, PROJECT_DIR, SCRAPER, TRANSLATOR, resolve_out_dir
from ..store import DATA_DIR, Store
from ..widgets import Card, Page, button, muted, open_path


class SettingsPage(Page):
    theme_changed = Signal(str)
    defaults_changed = Signal()

    def __init__(self, store: Store) -> None:
        super().__init__("Settings", "Changes are saved automatically.", scroll=True)
        self.store = store

        look = Card("Appearance")
        f = QFormLayout()
        f.setHorizontalSpacing(16)
        self.theme = QComboBox()
        self.theme.setAccessibleName("Theme")
        for key, label in (("system", "Follow Windows"), ("light", "Light"), ("dark", "Dark")):
            self.theme.addItem(label, key)
        self.theme.setCurrentIndex(max(self.theme.findData(store.get("theme")), 0))
        self.theme.currentIndexChanged.connect(self._theme)
        f.addRow("Theme", self.theme)
        look.body.addLayout(f)
        self.body.addWidget(look)

        defaults = Card("Defaults for new jobs")
        f = QFormLayout()
        f.setHorizontalSpacing(16)
        self.browser = QComboBox()
        self.browser.setAccessibleName("Default browser")
        for key, label in BROWSERS.items():
            self.browser.addItem(label, key)
        self.browser.setCurrentIndex(max(self.browser.findData(store.get("browser")), 0))
        self.profile = QLineEdit(store.get("profile") or "")
        self.profile.setPlaceholderText("None: start with a clean browser")
        self.profile.setAccessibleName("Default browser profile")
        self.language = QComboBox()
        self.language.setAccessibleName("Default site language")
        for key, label in LANGUAGES.items():
            self.language.addItem(label, key)
        self.language.setCurrentIndex(max(self.language.findData(store.get("language")), 0))
        self.out_dir = QLineEdit(store.get("out_dir") or "output")
        self.out_dir.setAccessibleName("Default output folder")
        browse = button("Browse...")
        browse.clicked.connect(self._browse_out)
        row = QHBoxLayout()
        row.addWidget(self.out_dir, 1)
        row.addWidget(browse)
        f.addRow("Browser", self.browser)
        f.addRow("Browser profile", self.profile)
        f.addRow("Site language", self.language)
        f.addRow("Output folder", row)
        f.addRow("", muted(f"Relative paths are inside {PROJECT_DIR} (default: output)." if FROZEN else
                           "Relative paths are inside the project folder, as with the command line "
                           "(default: output)."))
        defaults.body.addLayout(f)
        self.body.addWidget(defaults)
        self.browser.currentIndexChanged.connect(lambda *_: self._save("browser", self.browser.currentData()))
        self.language.currentIndexChanged.connect(lambda *_: self._save("language", self.language.currentData()))
        self.profile.editingFinished.connect(lambda: self._save("profile", self.profile.text().strip()))
        self.out_dir.editingFinished.connect(lambda: self._save("out_dir", self.out_dir.text().strip() or "output"))

        run = Card("Running the scraper")
        f = QFormLayout()
        f.setHorizontalSpacing(16)
        self.python = QLineEdit(store.get("python") or "")
        self.python.setPlaceholderText(sys.executable)
        self.python.setAccessibleName("Python interpreter")
        pick = button("Browse...")
        pick.clicked.connect(self._browse_python)
        row = QHBoxLayout()
        row.addWidget(self.python, 1)
        row.addWidget(pick)
        if not FROZEN:  # the packaged app runs its own bundled Python
            f.addRow("Python interpreter", row)
            f.addRow("", muted("Leave empty to use the interpreter running this app (it needs selenium and, for "
                               "content translation, deep-translator)."))
        else:
            self.python.hide()
            pick.hide()
        self.notify = QCheckBox("Desktop notification when the CAPTCHA needs you or a job ends")
        self.notify.setChecked(bool(store.get("notifications")))
        self.notify.toggled.connect(lambda on: self._save("notifications", on))
        self.auto_open = QCheckBox("Switch to Active scraping when a job starts")
        self.auto_open.setChecked(bool(store.get("auto_open_active")))
        self.auto_open.toggled.connect(lambda on: self._save("auto_open_active", on))
        self.max_lines = QSpinBox()
        self.max_lines.setRange(500, 100000)
        self.max_lines.setSingleStep(500)
        self.max_lines.setValue(int(store.get("console_max_lines") or 5000))
        self.max_lines.setAccessibleName("Console lines kept on screen")
        self.max_lines.valueChanged.connect(lambda n: self._save("console_max_lines", n))
        f.addRow("", self.notify)
        f.addRow("", self.auto_open)
        f.addRow("Console lines on screen", self.max_lines)
        f.addRow("", muted("The full output of every job is always kept in its log file."))
        run.body.addLayout(f)
        self.python.editingFinished.connect(lambda: self._save("python", self.python.text().strip()))
        self.body.addWidget(run)

        about = Card("Files")
        if FROZEN:
            about.add(muted(f"Results: {resolve_out_dir(store.get('out_dir'))}\n"
                            f"App data (history, logs, settings): {DATA_DIR}"))
        else:
            about.add(muted(f"Scraper: {SCRAPER}\nTranslator: {TRANSLATOR}\nProject folder (working directory): "
                            f"{PROJECT_DIR}\nApp data (history, logs, settings): {DATA_DIR}"))
        b = button("Open app data folder")
        b.clicked.connect(lambda: (DATA_DIR.mkdir(parents=True, exist_ok=True), open_path(DATA_DIR, self)))
        row = QHBoxLayout()
        row.addWidget(b)
        row.addStretch(1)
        about.body.addLayout(row)
        self.body.addWidget(about)
        self.body.addStretch(1)

    def _save(self, key: str, value) -> None:
        if self.store.get(key) != value:
            self.store.set(key, value)
            self.defaults_changed.emit()

    def _theme(self) -> None:
        self.store.set("theme", self.theme.currentData())
        self.theme_changed.emit(self.theme.currentData())

    def _browse_out(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Output folder", str(resolve_out_dir(self.out_dir.text())))
        if d:
            self.out_dir.setText(d)
            self._save("out_dir", d)

    def _browse_python(self) -> None:
        p, _ = QFileDialog.getOpenFileName(self, "Python interpreter", str(PROJECT_DIR), "python.exe (python*.exe)")
        if p:
            self.python.setText(p)
            self._save("python", p)

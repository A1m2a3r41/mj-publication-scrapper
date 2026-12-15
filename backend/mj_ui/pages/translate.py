"""Translate a finished output file with translate_output.py (separate *_en file; the original is kept)."""
from __future__ import annotations

import shutil
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (QCheckBox, QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
                               QPlainTextEdit, QProgressBar, QVBoxLayout)

from ..bridge import PROJECT_DIR, TRANSLATOR, child_command, resolve_out_dir
from ..controller import child_env
from ..process import ManagedProcess
from ..progress import RE_TRANSLATED
from ..store import Store
from ..widgets import Banner, button, muted, open_path


class TranslateDialog(QDialog):
    open_records = Signal(str)

    def __init__(self, store: Store, path: str = "", parent=None) -> None:
        super().__init__(parent)
        self.store = store
        self.setWindowTitle("Translate output to English")
        self.resize(720, 520)
        self.proc: ManagedProcess | None = None
        self.result: str = ""

        v = QVBoxLayout(self)
        v.setSpacing(12)
        v.addWidget(muted("Runs translate_output.py on a CSV or JSON file from the scraper. It writes a separate "
                          "<name>_en file next to it; the Portuguese original is not changed."))
        row = QHBoxLayout()
        self.file = QLineEdit(path)
        self.file.setAccessibleName("File to translate")
        browse = button("Browse...")
        browse.clicked.connect(self._browse)
        row.addWidget(QLabel("File"))
        row.addWidget(self.file, 1)
        row.addWidget(browse)
        v.addLayout(row)

        self.meta = QCheckBox("Translate metadata: legal nature and publication type (built-in glossary, offline)")
        self.meta.setChecked(True)
        self.meta.setEnabled(False)
        self.meta.setToolTip("translate_output.py always applies its glossary.")
        self.content = QCheckBox("Translate the publication content too (Google Translate; sends the public "
                                 "text online and takes longer)")
        v.addWidget(self.meta)
        v.addWidget(self.content)

        self.banner = Banner("info")
        self.banner.hide()
        v.addWidget(self.banner)
        self.busy = QProgressBar()
        self.busy.setRange(0, 0)
        self.busy.setProperty("thin", True)
        self.busy.setAccessibleName("Translation in progress")
        self.busy.hide()
        v.addWidget(self.busy)

        self.out = QPlainTextEdit()
        self.out.setObjectName("Console")
        self.out.setReadOnly(True)
        self.out.setFont(QFont("Consolas", 9))
        self.out.setAccessibleName("Translation output")
        v.addWidget(self.out, 1)

        btns = QHBoxLayout()
        self.run_btn = button("Translate", "primary")
        self.save_btn = button("Save a copy as...")
        self.open_btn = button("Open file")
        self.records_btn = button("Show in Extracted records")
        self.close_btn = button("Close")
        for b in (self.save_btn, self.open_btn, self.records_btn):
            b.setEnabled(False)
        btns.addWidget(self.run_btn)
        btns.addStretch(1)
        for b in (self.save_btn, self.open_btn, self.records_btn, self.close_btn):
            btns.addWidget(b)
        v.addLayout(btns)
        self.run_btn.clicked.connect(self._run)
        self.save_btn.clicked.connect(self._save_copy)
        self.open_btn.clicked.connect(lambda: open_path(self.result, self))
        self.records_btn.clicked.connect(self._show_records)
        self.close_btn.clicked.connect(self.reject)

    def _browse(self) -> None:
        start = self.file.text() or str(resolve_out_dir(self.store.get("out_dir")))
        p, _ = QFileDialog.getOpenFileName(self, "File to translate", start, "Scraper output (*.csv *.json)")
        if p:
            self.file.setText(p)

    def _run(self) -> None:
        src = Path(self.file.text().strip())
        if not src.is_file() or src.suffix.lower() not in (".csv", ".json"):
            QMessageBox.warning(self, "Choose a file", "Choose an existing .csv or .json output file.")
            return
        if src.stem.endswith("_en"):
            if QMessageBox.question(self, "Already translated?",
                                    "This looks like a translated copy already. Translate it again?") \
                    != QMessageBox.StandardButton.Yes:
                return
        argv = [*child_command(TRANSLATOR, self.store.get("python"), via_runner=False), str(src)]
        if self.content.isChecked():
            argv.append("--content")
        self.out.clear()
        self.out.appendPlainText("$ " + " ".join(["python", TRANSLATOR.name, src.name]
                                                 + (["--content"] if self.content.isChecked() else [])))
        self.result = ""
        self.proc = ManagedProcess(self)
        self.proc.output.connect(self._line)
        self.proc.finished.connect(self._done)
        try:
            self.proc.start(argv, cwd=str(PROJECT_DIR), env=child_env())
        except OSError as e:
            QMessageBox.warning(self, "Could not start", str(e))
            return
        self.run_btn.setEnabled(False)
        self.content.setEnabled(False)
        self.busy.show()
        self.banner.show_message("Translating...", "translate_output.py reports its result when it has finished "
                                                   "the whole file.", "info")
        for b in (self.save_btn, self.open_btn, self.records_btn):
            b.setEnabled(False)

    def _line(self, line: str) -> None:
        self.out.appendPlainText(line)
        if m := RE_TRANSLATED.match(line.strip()):
            self.result = m.group(2).strip()
            if not Path(self.result).is_absolute():
                self.result = str(PROJECT_DIR / self.result)

    def _done(self, code: int) -> None:
        self.busy.hide()
        self.run_btn.setEnabled(True)
        self.content.setEnabled(True)
        if code == 0 and self.result:
            self.banner.show_message("Translation finished", f"English copy written to {self.result}", "success")
            for b in (self.save_btn, self.open_btn, self.records_btn):
                b.setEnabled(True)
        else:
            self.banner.show_message("Translation failed", f"translate_output.py exited with code {code}; see the "
                                                           "output below.", "danger")

    def _save_copy(self) -> None:
        if not self.result:
            return
        p, _ = QFileDialog.getSaveFileName(self, "Save translated file", self.result,
                                           f"*{Path(self.result).suffix}")
        if p and Path(p).resolve() != Path(self.result).resolve():
            try:
                shutil.copyfile(self.result, p)
            except OSError as e:
                QMessageBox.warning(self, "Save failed", str(e))

    def _show_records(self) -> None:
        self.open_records.emit(self.result)
        self.accept()

    def reject(self) -> None:  # Esc, Close button and the window's X all end up here
        if self.proc and self.proc.running:
            if QMessageBox.question(self, "Stop translation?", "The translation is still running. Stop it?") \
                    != QMessageBox.StandardButton.Yes:
                return
            self.proc.kill_tree()
        super().reject()

"""Scraping history: every job with its settings, status and output files."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QBrush, QColor, QTextOption
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QHBoxLayout, QHeaderView, QLabel, QMessageBox,
                               QPlainTextEdit, QTableWidget, QTableWidgetItem)

from ..bridge import BROWSERS, JobConfig
from ..controller import JobController
from ..output_check import summary_lines
from ..store import Store
from ..theme import colors
from ..widgets import STATUS_TEXT, STATUS_TONE, Page, button, human_duration, human_time, open_path

COLUMNS = ["Job ID", "Executed", "Period", "Publication type", "Browser", "Status", "Records", "Duration",
           "Output"]


class HistoryPage(Page):
    open_records = Signal(str)
    translate_file = Signal(str)
    rerun = Signal(object)   # JobConfig

    def __init__(self, store: Store, controller: JobController) -> None:
        super().__init__("Scraping history", "Every job started from this app. Output files can be reopened "
                                             "without running the scraper again.")
        self.store, self.c = store, controller

        bar = QHBoxLayout()
        self.status_filter = QComboBox()
        self.status_filter.setAccessibleName("Filter by status")
        self.status_filter.addItem("All statuses", None)
        for key in ("completed", "interrupted", "failed", "running"):
            self.status_filter.addItem(STATUS_TEXT[key], key)
        self.status_filter.currentIndexChanged.connect(self.refresh)
        bar.addWidget(QLabel("Show"))
        bar.addWidget(self.status_filter)
        bar.addStretch(1)
        self.b_records = button("Open records", "primary")
        self.b_folder = button("Open folder")
        self.b_log = button("View log")
        self.b_translate = button("Translate...")
        self.b_rerun = button("Run again...", tooltip="Copy this job's settings into New scraping job.")
        self.b_delete = button("Remove from history", "danger",
                               tooltip="Removes the entry only; output files are kept.")
        for b in (self.b_records, self.b_folder, self.b_log, self.b_translate, self.b_rerun, self.b_delete):
            bar.addWidget(b)
        self.body.addLayout(bar)

        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.setSortingEnabled(False)
        self.table.setAccessibleName("Job history")
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(len(COLUMNS) - 1, QHeaderView.ResizeMode.Stretch)
        self.table.itemSelectionChanged.connect(self._update_buttons)
        self.table.doubleClicked.connect(lambda *_: self._records())
        self.body.addWidget(self.table, 1)

        self.detail_text = QPlainTextEdit()
        self.detail_text.setReadOnly(True)
        self.detail_text.setFixedHeight(130)
        self.detail_text.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.detail_text.setAccessibleName("Selected job details")
        self.body.addWidget(self.detail_text)

        self.b_records.clicked.connect(self._records)
        self.b_folder.clicked.connect(self._folder)
        self.b_log.clicked.connect(lambda: self._job() and open_path(self._job()["log_path"], self))
        self.b_translate.clicked.connect(lambda: self._job() and self.translate_file.emit(self._file(self._job())))
        self.b_rerun.clicked.connect(lambda: self._job() and self.rerun.emit(
            JobConfig.from_dict(self._job().get("config") or {})))
        self.b_delete.clicked.connect(self._delete)

        for sig in (controller.job_started, controller.job_finished):
            sig.connect(lambda *_: self.refresh())
        self.refresh()

    def showEvent(self, e) -> None:  # noqa: N802
        self.refresh()
        super().showEvent(e)

    def refresh(self, *_) -> None:
        want = self.status_filter.currentData()
        jobs = [j for j in self.store.jobs if want is None or j.get("status") == want
                or (want == "running" and j.get("status") == "translating")]
        selected = self._job()
        pal = colors(self.store.get("theme"))
        self.table.setRowCount(len(jobs))
        for r, j in enumerate(jobs):
            out = Path(j.get("csv_path") or "")
            values = [j["id"], human_time(j.get("started")), f"{j['date_from']} → {j['date_to']}",
                      j.get("pub_type_label", j.get("pub_type", "")) + (f" · {j['district']}" if j.get("district") else ""),
                      BROWSERS.get(j.get("browser", ""), j.get("browser", "")),
                      STATUS_TEXT.get(j["status"], j["status"]), f"{int(j.get('records') or 0):,}",
                      human_duration(j.get("duration_seconds") or None),
                      str(out) if out.name else "-"]
            for c, v in enumerate(values):
                item = QTableWidgetItem(v)
                item.setData(Qt.ItemDataRole.UserRole, j["id"])
                if c == 5:
                    tone = STATUS_TONE.get(j["status"], "neutral")
                    if tone in pal:
                        item.setForeground(QBrush(QColor(pal[tone])))
                if c == 6:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if c == 8 and out.name and not out.is_file():
                    item.setToolTip("This file no longer exists.")
                self.table.setItem(r, c, item)
        if selected:
            for r in range(self.table.rowCount()):
                if self.table.item(r, 0).data(Qt.ItemDataRole.UserRole) == selected["id"]:
                    self.table.selectRow(r)
                    break
        self._update_buttons()

    def _job(self) -> dict | None:
        rows = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        if not rows:
            return None
        return self.store.job(self.table.item(rows[0].row(), 0).data(Qt.ItemDataRole.UserRole))

    @staticmethod
    def _file(job: dict) -> str:
        for p in (job.get("csv_path"), job.get("json_path")):
            if p and Path(p).is_file():
                return p
        return ""

    def _update_buttons(self) -> None:
        job = self._job()
        has_file = bool(job and self._file(job))
        busy = bool(job and job.get("status") in ("running", "translating"))
        self.b_records.setEnabled(has_file)
        self.b_translate.setEnabled(has_file and not busy)
        self.b_folder.setEnabled(bool(job))
        self.b_log.setEnabled(bool(job and Path(job.get("log_path", "")).is_file()))
        self.b_rerun.setEnabled(bool(job and job.get("config")))
        self.b_delete.setEnabled(bool(job) and not busy)
        if not job:
            self.detail_text.setPlainText("Select a job to see its details.")
            return
        lines = [f"Command: {job.get('command', '-')}",
                 f"Windows processed: {job.get('windows_done', 0)} / {job.get('windows_total', 0)}    "
                 f"Exit code: {job.get('exit_code')}    Finished: {human_time(job.get('finished'))}",
                 f"CSV: {job.get('csv_path') or '-'}", f"JSON: {job.get('json_path') or '-'}"]
        if job.get("summary"):
            lines += ["Output check: " + line for line in summary_lines(job["summary"]) if not line.startswith("⚠")]
        if job.get("translated_files"):
            lines.append("English copy: " + ", ".join(job["translated_files"]))
        if job.get("note"):
            lines.append("Note: " + job["note"].strip())
        for w in job.get("warnings") or []:
            lines.append("⚠ " + w)
        self.detail_text.setPlainText("\n".join(lines))

    def _records(self) -> None:
        job = self._job()
        if job and self._file(job):
            self.open_records.emit(self._file(job))

    def _folder(self) -> None:
        job = self._job()
        if job:
            open_path(Path(job.get("csv_path") or ".").parent, self)

    def _delete(self) -> None:
        job = self._job()
        if not job:
            return
        if QMessageBox.question(self, "Remove from history?",
                                f"Remove job {job['id']} from the history?\n\nIts output files and log are kept "
                                "on disk.") == QMessageBox.StandardButton.Yes:
            self.store.delete_job(job["id"])
            self.refresh()

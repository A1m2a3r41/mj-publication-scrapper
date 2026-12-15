"""Active scraping: live progress parsed from the scraper's own output, the CAPTCHA prompt, controls, console."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QFont, QGuiApplication, QTextCursor
from PySide6.QtWidgets import (QFormLayout, QGridLayout, QHBoxLayout, QLabel, QMessageBox, QPlainTextEdit,
                               QProgressBar, QStackedWidget, QVBoxLayout, QWidget)

from ..bridge import BROWSERS, SITE_RESULT_LIMIT, resolve_out_dir
from ..controller import JobController
from ..output_check import summary_lines
from ..progress import MAX_PAGES_PER_SEARCH, STAGE_INDEX
from ..store import Store
from ..widgets import (Banner, Card, Collapsible, Page, Pill, StatCard, Stepper, button, human_duration, muted,
                       open_path, set_prop)


class ActivePage(Page):
    open_records = Signal(str)       # file path
    translate_file = Signal(str)     # file path
    new_job = Signal()

    def __init__(self, store: Store, controller: JobController) -> None:
        super().__init__("Active scraping", "Live progress of the running job.", scroll=True)
        self.store, self.c = store, controller
        self.pill = Pill("Idle", "neutral")
        self.actions.addWidget(self.pill)

        self.stack = QStackedWidget()
        self.body.addWidget(self.stack, 1)
        self.stack.addWidget(self._empty_state())
        self.stack.addWidget(self._job_view())

        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self._tick)

        controller.job_started.connect(self._on_started)
        controller.progress.connect(self.refresh)
        controller.console.connect(self._append)
        controller.captcha.connect(self._on_captcha)
        controller.job_finished.connect(self._on_finished)
        controller.force_stop_available.connect(lambda: self.force_btn.show())

    # --------------------------------------------------------------------------------------------- layout
    def _empty_state(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        card = Card("No scraping job is running")
        card.add(muted("Start a job from New scraping job. Its progress, the CAPTCHA prompts and the scraper's "
                       "console output will appear here."))
        b = button("New scraping job", "primary")
        b.clicked.connect(self.new_job.emit)
        row = QHBoxLayout()
        row.addWidget(b)
        row.addStretch(1)
        card.body.addLayout(row)
        v.addWidget(card)
        v.addStretch(1)
        return w

    def _job_view(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(16)

        # CAPTCHA prompt
        self.captcha_banner = Banner("warning")
        self.skip_btn_banner = button("Skip this window", tooltip="Same as pressing Enter in the scraper's "
                                                                  "terminal: this window is skipped.")
        self.skip_btn_banner.clicked.connect(self._skip)
        self.captcha_banner.buttons.addWidget(self.skip_btn_banner)
        self.captcha_banner.hide()
        v.addWidget(self.captcha_banner)

        # result banner (after the job ends)
        self.result_banner = Banner("success")
        self.result_banner.hide()
        v.addWidget(self.result_banner)

        # progress
        prog = Card("Progress")
        self.stepper = Stepper()
        prog.add(self.stepper)
        top = QHBoxLayout()
        top.setSpacing(16)
        self.percent = QLabel("0%")
        self.percent.setObjectName("BigPercent")
        self.percent.setMinimumWidth(110)
        top.addWidget(self.percent)
        right = QVBoxLayout()
        right.setSpacing(2)
        self.phase = QLabel("-")
        self.phase.setObjectName("SummaryValue")
        self.phase.setWordWrap(True)
        self.windows_line = muted()
        right.addWidget(self.phase)
        right.addWidget(self.windows_line)
        top.addLayout(right, 1)
        prog.body.addLayout(top)
        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setAccessibleName("Overall progress, estimated")
        prog.add(self.bar)
        self.busy = QProgressBar()  # moving bar while a step has no countable progress (saving, verifying...)
        self.busy.setRange(0, 0)
        self.busy.setProperty("thin", True)
        self.busy.setAccessibleName("Working")
        self.busy.hide()
        prog.add(self.busy)

        self.window_box = QWidget()
        wl = QVBoxLayout(self.window_box)
        wl.setContentsMargins(0, 6, 0, 0)
        wl.setSpacing(4)
        self.window_line = QLabel()
        self.window_line.setWordWrap(True)
        self.window_bar = QProgressBar()
        self.window_bar.setRange(0, SITE_RESULT_LIMIT)
        self.window_bar.setProperty("thin", True)
        self.window_bar.setAccessibleName("Current window: results extracted, out of the site's maximum")
        wl.addWidget(self.window_line)
        wl.addWidget(self.window_bar)
        prog.add(self.window_box)
        self.progress_note = muted(
            f"Estimated: completed windows, plus the current window measured against the site's limit of "
            f"{SITE_RESULT_LIMIT} results per search ({MAX_PAGES_PER_SEARCH} pages of 20). A window with fewer "
            "results finishes early. After scraping, the files are saved, then read back and verified.")
        prog.add(self.progress_note)
        v.addWidget(prog)

        # output summary (after the files have been verified)
        self.summary_card = Card("Output summary", "The finished files, read back and checked by the app. "
                                                   "Nothing in them is changed.")
        self.summary_text = QLabel()
        self.summary_text.setWordWrap(True)
        self.summary_text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.summary_card.add(self.summary_text)
        self.summary_card.hide()
        v.addWidget(self.summary_card)

        # stats
        grid = QGridLayout()
        grid.setSpacing(14)
        self.st_records = StatCard("Records extracted")
        self.st_window = StatCard("Current window")
        self.st_page = StatCard("Current page")
        self.st_elapsed = StatCard("Elapsed")
        self.st_eta = StatCard("Estimated remaining")
        self.st_windows = StatCard("Windows completed")
        for i, card in enumerate((self.st_records, self.st_windows, self.st_window, self.st_page, self.st_elapsed,
                                  self.st_eta)):
            grid.addWidget(card, i // 3, i % 3)
        v.addLayout(grid)

        # controls
        ctl = Card("Controls")
        row = QHBoxLayout()
        row.setSpacing(8)
        self.stop_btn = button("Stop scraping", "danger", "Stops like Ctrl+C: records collected so far are "
                                                           "saved, then the browser closes.")
        self.force_btn = button("Force stop", "danger", "Ends the scraper, its driver and the browser at once.")
        self.skip_btn = button("Skip current window", tooltip="Available while the scraper waits for the CAPTCHA.")
        self.logs_btn = button("View logs")
        self.folder_btn = button("Open output folder")
        self.records_btn = button("View records")
        self.translate_btn = button("Translate...")
        self.again_btn = button("New job", "primary")
        for b in (self.stop_btn, self.force_btn, self.skip_btn, self.logs_btn, self.folder_btn, self.records_btn,
                  self.translate_btn, self.again_btn):
            row.addWidget(b)
        row.addStretch(1)
        ctl.body.addLayout(row)
        ctl.add(muted("Pause/resume isn't offered: the scraper has no safe way to pause in the middle of a "
                      "window. Stopping keeps every record extracted so far."))
        self.stop_btn.clicked.connect(self._stop)
        self.force_btn.clicked.connect(self._force)
        self.skip_btn.clicked.connect(self._skip)
        self.logs_btn.clicked.connect(self._open_log)
        self.folder_btn.clicked.connect(self._open_folder)
        self.records_btn.clicked.connect(lambda: self.open_records.emit(self._best_file()))
        self.translate_btn.clicked.connect(lambda: self.translate_file.emit(self._best_file()))
        self.again_btn.clicked.connect(self.new_job.emit)
        v.addWidget(ctl)

        # details
        det = Card("Job details")
        self.details = QFormLayout()
        self.details.setHorizontalSpacing(16)
        self.detail_labels: dict[str, QLabel] = {}
        for key in ("Job", "Date range", "Publication type", "District", "Browser", "CSV file", "JSON file",
                    "Command"):
            val = QLabel("-")
            val.setWordWrap(True)
            val.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            k = QLabel(key)
            k.setObjectName("SummaryKey")
            self.details.addRow(k, val)
            self.detail_labels[key] = val
        det.body.addLayout(self.details)
        self.warn_label = QLabel()
        self.warn_label.setObjectName("ErrorText")
        self.warn_label.setWordWrap(True)
        self.warn_label.hide()
        det.add(self.warn_label)
        v.addWidget(det)

        # console
        con = QWidget()
        cl = QVBoxLayout(con)
        cl.setContentsMargins(0, 0, 0, 0)
        self.console = QPlainTextEdit()
        self.console.setObjectName("Console")
        self.console.setReadOnly(True)
        self.console.setAccessibleName("Scraper console output")
        self.console.setFont(QFont("Consolas", 9))
        self.console.setMinimumHeight(260)
        self.console.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.console.setMaximumBlockCount(int(self.store.get("console_max_lines") or 5000))
        cl.addWidget(self.console)
        con_card = Card()
        coll = Collapsible("Live console output", con, expanded=True)
        copy = button("Copy")
        copy.clicked.connect(lambda: QGuiApplication.clipboard().setText(self.console.toPlainText()))
        coll.head.addWidget(copy)
        con_card.add(coll)
        v.addWidget(con_card)
        return w

    # ---------------------------------------------------------------------------------------------- events
    def _on_started(self, job: dict) -> None:
        self.console.clear()
        self.result_banner.hide()
        self.force_btn.hide()
        self.stack.setCurrentIndex(1)
        self.timer.start()
        self.refresh()

    def _on_captcha(self, waiting: bool) -> None:
        st = self.c.state
        if waiting:
            self.captcha_banner.show_message(
                "Action needed in the browser window",
                f"Window {st.current_window}/{st.total_windows} ({st.window_from} → {st.window_to}): solve "
                "the reCAPTCHA, then press Search (Pesquisar) in the browser. Extraction continues automatically "
                "when the results appear.", "warning", busy=True)
        else:
            self.captcha_banner.hide()
        self.refresh()

    def _on_finished(self, job: dict) -> None:
        self.timer.stop()
        self.force_btn.hide()
        status = job["status"]
        text = (f"{job['windows_done']}/{job['windows_total']} windows processed, {job['records']} publication(s) "
                f"saved in {human_duration(job['duration_seconds'])}.")
        if job.get("translated_files"):
            text += " English copy: " + ", ".join(Path(p).name for p in job["translated_files"]) + "."
        if job.get("note"):
            text += " " + job["note"]
        title, tone = {"completed": ("Scraping completed", "success"),
                       "interrupted": ("Scraping stopped: partial results saved", "warning"),
                       "failed": ("Scraping failed", "danger")}.get(status, (status, "info"))
        if status == "completed" and job.get("warnings"):
            title, tone = "Scraping completed, with warnings", "warning"
            text += " See the warnings under Job details."
        self.result_banner.show_message(title, text, tone)
        self.refresh()

    def _append(self, line: str) -> None:
        sb = self.console.verticalScrollBar()
        at_end = sb.value() >= sb.maximum() - 4
        self.console.appendPlainText(line)
        if at_end:
            self.console.moveCursor(QTextCursor.MoveOperation.End)
            sb.setValue(sb.maximum())

    def _tick(self) -> None:
        self.st_elapsed.set(human_duration(self.c.elapsed()))
        eta = self.c.remaining_estimate()
        stage = self.c.state.stage
        if not self.c.running:
            self.st_eta.set("-", "Job finished")
        elif STAGE_INDEX[stage] >= STAGE_INDEX["save"]:
            self.st_eta.set("Finishing", "Saving and checking the files")
        elif eta is None:
            self.st_eta.set("-", "Known once data comes in, or from past jobs")
        else:
            basis = "from this run's pace" if self.c.state.scrape_fraction >= 0.02 else "from past jobs"
            self.st_eta.set(human_duration(eta), f"Rough estimate {basis}, incl. CAPTCHA time")

    def refresh(self) -> None:
        job, st = self.c.job, self.c.state
        if not job:
            self.stack.setCurrentIndex(0)
            self.pill.set("Idle", "neutral")
            return
        self.stack.setCurrentIndex(1)
        running = self.c.running
        if running and st.waiting_captcha:
            self.pill.set("Waiting for CAPTCHA", "warning")
        else:
            self.pill.set_status(job["status"])

        # stages
        stage = st.stage
        multi = st.total_windows > 1 and st.current_window
        win = f" {st.current_window}/{st.total_windows}" if multi else ""
        labels = {"captcha": f"Search & CAPTCHA{win}", "scrape": f"Scraping data{win}"}
        self.stepper.set_state(self.c.stages(), stage, attention=st.waiting_captcha,
                               final=job["status"] if stage == "done" else None, labels=labels)

        # overall estimate
        pct = self.c.overall_percent()
        finished = stage == "done"
        self.percent.setText(f"{pct}%" if finished or pct == 0 else f"≈{pct}%")
        self.bar.setValue(pct)
        tone = {"completed": "success", "interrupted": "warning", "failed": "danger"}.get(job["status"], "") \
            if finished else ""
        if self.bar.property("tone") != tone:
            set_prop(self.bar, "tone", tone)
        self.phase.setText(st.phase)
        self.windows_line.setText(
            f"Search windows: {st.windows_done} / {st.total_windows} completed · {st.records:,} records "
            f"extracted")
        self.busy.setVisible(running and (stage in ("prepare", "save", "verify", "translate")
                                          or (stage == "captcha" and not st.waiting_captcha)))

        # the window being scraped
        in_window = running and stage in ("captcha", "scrape")
        self.window_box.setVisible(in_window)
        if in_window:
            if stage == "captcha":
                self.window_line.setText(
                    f"Window {st.current_window}/{st.total_windows} ({st.window_from} → {st.window_to}): "
                    + ("waiting for the CAPTCHA and Search" if st.waiting_captcha else "preparing the search"))
            else:
                self.window_line.setText(
                    f"Window {st.current_window}/{st.total_windows} ({st.window_from} → {st.window_to}): "
                    f"{st.window_records:,} of up to {SITE_RESULT_LIMIT} results · page {st.page} of up to "
                    f"{MAX_PAGES_PER_SEARCH}")
            self.window_bar.setValue(min(st.window_records, SITE_RESULT_LIMIT))
        self.progress_note.setVisible(not finished)

        # output summary
        summary = job.get("summary")
        self.summary_card.setVisible(bool(summary))
        if summary:
            self.summary_text.setText("\n".join(summary_lines(summary)))

        self.st_records.set(f"{st.records:,}", f"{st.window_records:,} in this window" if in_window else "")
        self.st_windows.set(f"{st.windows_done} / {st.total_windows}")
        if st.current_window:
            self.st_window.set(f"{st.current_window} / {st.total_windows}", f"{st.window_from} → {st.window_to}")
        else:
            self.st_window.set("-", "Not started yet")
        if st.page:
            self.st_page.set(f"{st.page}", f"of up to {MAX_PAGES_PER_SEARCH} · row {st.row} of {st.page_rows}")
        else:
            self.st_page.set("-", "No results page open")
        self._tick()

        D = self.detail_labels
        D["Job"].setText(f"{job['id']}, started {job['started'].replace('T', ' ')}")
        D["Date range"].setText(f"{job['date_from']} → {job['date_to']} ({job['period_label']})")
        D["Publication type"].setText(job["pub_type_label"])
        D["District"].setText(job.get("district") or "All districts")
        D["Browser"].setText(BROWSERS.get(job["browser"], job["browser"]))
        D["CSV file"].setText(st.csv_path or job["csv_path"])
        D["JSON file"].setText(st.json_path or job["json_path"])
        D["Command"].setText(job["command"])
        warnings = job.get("warnings") or st.warnings
        self.warn_label.setText("\n".join("⚠ " + w for w in dict.fromkeys(warnings)))
        self.warn_label.setVisible(bool(warnings))

        self.stop_btn.setVisible(running)
        self.stop_btn.setEnabled(running and not self.c.stop_requested
                                 and (stage in ("prepare", "captcha", "scrape") or job["status"] == "translating"))
        self.stop_btn.setText("Stopping..." if self.c.stop_requested else
                              ("Stop translation" if job["status"] == "translating" else "Stop scraping"))
        self.skip_btn.setVisible(running)
        self.skip_btn.setEnabled(running and st.waiting_captcha and not self.c.stop_requested)
        self.skip_btn_banner.setEnabled(self.skip_btn.isEnabled())
        has_file = bool(self._best_file())
        self.records_btn.setEnabled(has_file)
        self.translate_btn.setVisible(not running)
        self.translate_btn.setEnabled(has_file)
        self.again_btn.setVisible(not running)

    # --------------------------------------------------------------------------------------------- actions
    def _best_file(self) -> str:
        job = self.c.job
        if not job:
            return ""
        for p in (self.c.state.csv_path, job.get("csv_path"), job.get("json_path")):
            if p and Path(p).is_file():
                return p
        return ""

    def _stop(self) -> None:
        if self.c.job and self.c.job["status"] == "translating":
            self.c.stop()
            return
        ans = QMessageBox.question(
            self, "Stop scraping?",
            "Stop the scraper now?\n\nRecords already extracted stay saved in the CSV and JSON files. "
            "The browser window will close.")
        if ans == QMessageBox.StandardButton.Yes:
            self.c.stop()
            self.refresh()

    def _force(self) -> None:
        ans = QMessageBox.warning(
            self, "Force stop?",
            "The scraper hasn't stopped by itself. Force stop ends it, its driver and the browser "
            "immediately.\n\nThe CSV already holds every extracted record, but the JSON may miss the last "
            "page and a temporary browser profile copy may be left in your TEMP folder.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if ans == QMessageBox.StandardButton.Yes:
            self.c.force_stop()

    def _skip(self) -> None:
        if self.c.skip_window():
            self.captcha_banner.show_message("Skipping this window", "The scraper moves on to the next window.",
                                             "info", busy=True)

    def _open_log(self) -> None:
        if self.c.job:
            open_path(self.c.job["log_path"], self)

    def _open_folder(self) -> None:
        if self.c.job:
            folder = Path(self.c.job["csv_path"]).parent
        else:
            folder = resolve_out_dir(self.store.get("out_dir"))
        folder.mkdir(parents=True, exist_ok=True)
        open_path(folder, self)

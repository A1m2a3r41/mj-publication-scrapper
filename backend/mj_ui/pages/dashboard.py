"""Dashboard: totals from the job history, the running job, recent activity."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QAbstractItemView, QGridLayout, QHBoxLayout, QHeaderView, QTableWidget,
                               QTableWidgetItem)

from ..controller import JobController
from ..store import Store
from ..widgets import STATUS_TEXT, Card, Page, StatCard, button, human_duration, human_time, muted

RECENT = 8


class DashboardPage(Page):
    new_job = Signal()
    show_active = Signal()
    show_history = Signal()

    def __init__(self, store: Store, controller: JobController) -> None:
        super().__init__("Dashboard", "Overview of your scraping jobs on publicacoes.mj.pt.", scroll=True)
        self.store, self.c = store, controller
        self.quick = button("New scraping job", "primary")
        self.quick.clicked.connect(self._quick)
        self.actions.addWidget(self.quick)

        self.grid = QGridLayout()
        self.grid.setSpacing(14)
        self.s_total = StatCard("Total jobs")
        self.s_records = StatCard("Records extracted")
        self.s_running = StatCard("Running now")
        self.s_ok = StatCard("Successful jobs")
        self.s_bad = StatCard("Failed or interrupted")
        self.cards = [self.s_total, self.s_records, self.s_running, self.s_ok, self.s_bad]
        self._cols = 0
        self.body.addLayout(self.grid)

        recent = Card("Recent activity")
        view_all = button("View history")
        view_all.clicked.connect(self.show_history.emit)
        recent.head_actions.addWidget(view_all)
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["Started", "Period", "Publication type", "Status", "Records",
                                              "Duration"])
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.table.setAlternatingRowColors(True)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setMinimumHeight(300)
        self.table.setAccessibleName("Recent jobs")
        recent.add(self.table)
        self.empty = muted("No jobs yet. Start your first scraping job to see it here.")
        recent.add(self.empty)
        self.body.addWidget(recent)

        hint = Card("How a job runs")
        hint.add(muted("1. Choose the period and filters.  2. Start: a browser opens with the search form "
                       "pre-filled.  3. Solve the CAPTCHA and press Search in that browser (once per 10-day "
                       "window).  4. The scraper opens every result's details and saves them to CSV and JSON.  "
                       "5. Browse, filter, export or translate the records here."))
        self.body.addWidget(hint)
        self.body.addStretch(1)

        for sig in (controller.job_started, controller.job_finished):
            sig.connect(lambda *_: self.refresh())
        controller.progress.connect(self._refresh_running)
        self.refresh()

    def resizeEvent(self, e) -> None:  # noqa: N802
        cols = 5 if self.width() >= 1100 else 3 if self.width() >= 700 else 2
        if cols != self._cols:
            self._cols = cols
            for card in self.cards:
                self.grid.removeWidget(card)
            for i, card in enumerate(self.cards):
                self.grid.addWidget(card, i // cols, i % cols)
        super().resizeEvent(e)

    def showEvent(self, e) -> None:  # noqa: N802
        self.refresh()
        super().showEvent(e)

    def _quick(self) -> None:
        (self.show_active if self.c.running else self.new_job).emit()

    def _refresh_running(self) -> None:
        if self.c.running:
            st = self.c.state
            self.s_running.set("1", f"≈{self.c.overall_percent()}% · window {st.current_window or '-'} / "
                                    f"{st.total_windows} · {st.records:,} records. {st.phase}")
        else:
            self.s_running.set("0", "No job running")
        self.quick.setText("View active job" if self.c.running else "New scraping job")

    def refresh(self) -> None:
        s = self.store.stats()
        self.s_total.set(str(s["total"]), "All jobs in the history")
        self.s_records.set(f"{s['records']:,}", "Publications saved, all jobs")
        self.s_ok.set(str(s["completed"]), "All windows processed")
        self.s_bad.set(str(s["unsuccessful"]), "Stopped early or errored")
        self._refresh_running()

        jobs = self.store.jobs[:RECENT]
        self.table.setRowCount(len(jobs))
        for r, j in enumerate(jobs):
            values = [human_time(j.get("started")), f"{j['date_from']} → {j['date_to']}",
                      j.get("pub_type_label", j.get("pub_type", "")), STATUS_TEXT.get(j["status"], j["status"]),
                      f"{int(j.get('records') or 0):,}", human_duration(j.get("duration_seconds") or None)]
            for c, v in enumerate(values):
                item = QTableWidgetItem(v)
                if c == 4:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.table.setItem(r, c, item)
        self.table.setVisible(bool(jobs))
        self.empty.setVisible(not jobs)

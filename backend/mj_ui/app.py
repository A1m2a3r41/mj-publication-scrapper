"""Main window: sidebar navigation, pages, notifications, safe shutdown."""
from __future__ import annotations

import sys

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QGuiApplication, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (QApplication, QButtonGroup, QFrame, QHBoxLayout, QLabel, QMainWindow, QMessageBox,
                               QPushButton, QStackedWidget, QSystemTrayIcon, QVBoxLayout, QWidget)

from .bridge import APP_NAME, JobConfig
from .controller import JobController
from .pages.active import ActivePage
from .pages.dashboard import DashboardPage
from .pages.history import HistoryPage
from .pages.new_job import NewJobPage
from .pages.records import RecordsPage
from .pages.settings import SettingsPage
from .pages.translate import TranslateDialog
from .progress import STAGES
from .store import Store
from .theme import apply_theme

NAV = [("dashboard", "Dashboard"), ("new", "New scraping job"), ("active", "Active scraping"),
       ("records", "Extracted records"), ("history", "Scraping history"), ("settings", "Settings")]


def app_icon() -> QIcon:
    pm = QPixmap(64, 64)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(QColor("#2563EB"))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRoundedRect(QRectF(2, 2, 60, 60), 14, 14)
    p.setPen(QColor("#FFFFFF"))
    f = QFont("Segoe UI", 22)
    f.setBold(True)
    p.setFont(f)
    p.drawText(QRectF(0, 0, 64, 64), Qt.AlignmentFlag.AlignCenter, "MJ")
    p.end()
    return QIcon(pm)


class MainWindow(QMainWindow):
    def __init__(self, app: QApplication) -> None:
        super().__init__()
        self.app = app
        self.store = Store()
        self.controller = JobController(self.store, self)
        self._quit_after_stop = False
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(app_icon())
        self.resize(1360, 860)
        self.setMinimumSize(820, 600)

        root = QWidget()
        root.setObjectName("Content")
        h = QHBoxLayout(root)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        h.addWidget(self._sidebar())
        self.pages = QStackedWidget()
        h.addWidget(self.pages, 1)
        self.setCentralWidget(root)

        s, c = self.store, self.controller
        self.page_dashboard = DashboardPage(s, c)
        self.page_new = NewJobPage(s, c)
        self.page_active = ActivePage(s, c)
        self.page_records = RecordsPage(s)
        self.page_history = HistoryPage(s, c)
        self.page_settings = SettingsPage(s)
        self.page_index: dict[str, int] = {}
        for key, page in (("dashboard", self.page_dashboard), ("new", self.page_new), ("active", self.page_active),
                          ("records", self.page_records), ("history", self.page_history),
                          ("settings", self.page_settings)):
            self.page_index[key] = self.pages.addWidget(page)

        # navigation between pages
        self.page_dashboard.new_job.connect(lambda: self.go("new"))
        self.page_dashboard.show_active.connect(lambda: self.go("active"))
        self.page_dashboard.show_history.connect(lambda: self.go("history"))
        self.page_new.start_requested.connect(self.start_job)
        self.page_active.new_job.connect(lambda: self.go("new"))
        self.page_active.open_records.connect(self.show_records)
        self.page_active.translate_file.connect(self.translate)
        self.page_records.translate_file.connect(self.translate)
        self.page_history.open_records.connect(self.show_records)
        self.page_history.translate_file.connect(self.translate)
        self.page_history.rerun.connect(self.rerun)
        self.page_settings.theme_changed.connect(self.apply_theme)
        self.page_settings.defaults_changed.connect(self._defaults_changed)

        c.job_started.connect(self._on_job_started)
        c.progress.connect(self._update_sidebar_status)
        c.captcha.connect(self._on_captcha)
        c.job_finished.connect(self._on_job_finished)

        self.tray: QSystemTrayIcon | None = None
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray = QSystemTrayIcon(app_icon(), self)
            self.tray.setToolTip(APP_NAME)
            self.tray.activated.connect(lambda *_: (self.showNormal(), self.raise_(), self.activateWindow()))
            self.tray.messageClicked.connect(lambda: (self.showNormal(), self.raise_(), self.activateWindow()))
            self.tray.show()

        QGuiApplication.styleHints().colorSchemeChanged.connect(
            lambda *_: self.store.get("theme") == "system" and self.apply_theme("system"))
        self.go("dashboard")
        self._update_sidebar_status()

    # ------------------------------------------------------------------------------------------- sidebar
    def _sidebar(self) -> QWidget:
        side = QFrame()
        side.setObjectName("Sidebar")
        side.setFixedWidth(232)
        v = QVBoxLayout(side)
        v.setContentsMargins(14, 20, 14, 16)
        v.setSpacing(4)
        brand = QLabel(APP_NAME)
        brand.setObjectName("Brand")
        brand.setWordWrap(True)
        sub = QLabel("publicacoes.mj.pt")
        sub.setObjectName("BrandSub")
        v.addWidget(brand)
        v.addWidget(sub)
        v.addSpacing(18)
        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        self.nav_buttons: dict[str, QPushButton] = {}
        for key, label in NAV:
            b = QPushButton(label)
            b.setObjectName("Nav")
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setAccessibleName(label)
            b.clicked.connect(lambda _=False, k=key: self.go(k))
            self.nav_group.addButton(b)
            self.nav_buttons[key] = b
            v.addWidget(b)
        v.addStretch(1)
        self.side_status = QLabel()
        self.side_status.setObjectName("SidebarFoot")
        self.side_status.setWordWrap(True)
        v.addWidget(self.side_status)
        return side

    def go(self, key: str) -> None:
        self.pages.setCurrentIndex(self.page_index[key])
        self.nav_buttons[key].setChecked(True)

    def _update_sidebar_status(self) -> None:
        c = self.controller
        if c.running:
            st = c.state
            if st.waiting_captcha:
                text = f"● Waiting for CAPTCHA\nWindow {st.current_window}/{st.total_windows}"
            else:
                stage = dict(STAGES).get(st.stage, "Running")
                text = (f"● {stage} · ≈{c.overall_percent()}%\n"
                        f"{st.windows_done}/{st.total_windows} windows · {st.records:,} records")
            self.nav_buttons["active"].setText("Active scraping  ●")
        else:
            text = "No job running"
            self.nav_buttons["active"].setText("Active scraping")
        self.side_status.setText(text)

    # ----------------------------------------------------------------------------------------------- jobs
    def start_job(self, cfg: JobConfig) -> None:
        try:
            self.controller.start(cfg)
        except ValueError as e:
            QMessageBox.warning(self, "Cannot start", str(e))
            return

    def _on_job_started(self, job: dict) -> None:
        if self.store.get("auto_open_active"):
            self.go("active")
        self._update_sidebar_status()

    def _notify(self, title: str, text: str) -> None:
        if self.store.get("notifications") and self.tray:
            self.tray.showMessage(title, text, app_icon(), 8000)
        QApplication.alert(self)

    def _on_captcha(self, waiting: bool) -> None:
        self._update_sidebar_status()
        if waiting:
            st = self.controller.state
            self._notify("CAPTCHA needed", f"Window {st.current_window}/{st.total_windows}: solve the CAPTCHA and "
                                           "press Search in the browser window.")

    def _on_job_finished(self, job: dict) -> None:
        self._update_sidebar_status()
        self.page_records.refresh_files()
        self.page_new.refresh()
        self._notify({"completed": "Scraping completed", "interrupted": "Scraping stopped",
                      "failed": "Scraping failed"}.get(job["status"], "Scraping ended"),
                     f"{job['records']} publication(s) saved.")
        if self._quit_after_stop:
            QTimer.singleShot(300, self.close)

    def show_records(self, path: str) -> None:
        if path:
            self.page_records.load(path)
        self.go("records")

    def translate(self, path: str) -> None:
        dlg = TranslateDialog(self.store, path, self)
        dlg.open_records.connect(self.show_records)
        dlg.exec()
        self.page_records.refresh_files()

    def rerun(self, cfg: JobConfig) -> None:
        self.page_new.load_config(cfg)
        self.go("new")

    def apply_theme(self, mode: str) -> None:
        apply_theme(self.app, mode)
        self.page_history.refresh()

    def _defaults_changed(self) -> None:
        self.page_records.refresh_files()

    # ------------------------------------------------------------------------------------------- shutdown
    def closeEvent(self, e) -> None:  # noqa: N802
        c = self.controller
        if not c.running:
            if self.tray:
                self.tray.hide()
            e.accept()
            return
        if self._quit_after_stop:
            ans = QMessageBox.question(
                self, "Still stopping",
                "The scraper is still saving and closing the browser. Force it to end and quit now?")
            if ans == QMessageBox.StandardButton.Yes:
                c.force_stop()
            e.ignore()
            return
        ans = QMessageBox.question(
            self, "A job is running",
            "A scraping job is still running.\n\nStop it (records extracted so far are saved) and quit?")
        if ans == QMessageBox.StandardButton.Yes:
            self._quit_after_stop = True
            c.stop()
            self.go("active")
        e.ignore()


def main() -> int:
    if sys.platform == "win32":
        try:  # own taskbar icon/group instead of python.exe's
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("mj.publications.scraper.ui")
        except (AttributeError, OSError):
            pass
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setWindowIcon(app_icon())
    app.setQuitOnLastWindowClosed(True)
    win = MainWindow(app)
    apply_theme(app, win.store.get("theme"))
    win.show()
    win.pages.setFocus()  # no keyboard-focus ring on the first sidebar button at start-up
    return app.exec()

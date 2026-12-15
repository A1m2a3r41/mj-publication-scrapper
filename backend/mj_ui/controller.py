"""Runs one scraping job at a time: starts mj_search_selenium.py, follows its output, records the job in the
history, and optionally runs translate_output.py on the result files afterwards."""
from __future__ import annotations

import os
import time
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal

from .bridge import PROJECT_DIR, SCRAPER, TRANSLATOR, JobConfig, child_command, fmt_dmy, pub_type_label
from .output_check import summarize, summary_lines
from .process import BackgroundTask, ManagedProcess
from .progress import RE_TRANSLATED, STAGE_INDEX, STAGES, ProgressState
from .store import LOG_DIR, RUN_DIR, Store

FORCE_STOP_AFTER_S = 20  # offer "Force stop" if a graceful stop has not finished after this long


def child_env(extra: dict | None = None) -> dict:
    env = os.environ.copy()
    env.update(PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
    env.update(extra or {})
    return env


class JobController(QObject):
    job_started = Signal(dict)
    progress = Signal()          # self.state / self.job changed
    console = Signal(str)        # one line for the live console
    captcha = Signal(bool)       # waiting for the user's CAPTCHA solve (True) or not any more (False)
    job_finished = Signal(dict)
    force_stop_available = Signal()

    def __init__(self, store: Store, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.store = store
        self.job: dict | None = None
        self.cfg: JobConfig | None = None
        self.state = ProgressState()
        self.started_at: float | None = None
        self.ended_at: float | None = None
        self.stop_requested = False
        self._proc: ManagedProcess | None = None
        self._tproc: ManagedProcess | None = None
        self._translate_queue: list[Path] = []
        self._final_status = "completed"
        self._stop_file: Path | None = None
        self._log = None

    # ---------------------------------------------------------------------------------------------- state
    @property
    def running(self) -> bool:
        return self.job is not None and self.job.get("status") in ("running", "translating")

    def elapsed(self) -> float:
        if self.started_at is None:
            return 0.0
        return (self.ended_at or time.monotonic()) - self.started_at

    def stages(self) -> list[tuple[str, str]]:
        """The stages this job goes through (English copy only when it was requested)."""
        with_tr = bool(self.cfg and self.cfg.post_translate)
        return [(k, label) for k, label in STAGES if k != "translate" or with_tr]

    def overall_percent(self) -> int:
        """Estimated share of the whole job: scraping (windows, plus the current window against the site's
        200-result cap), then saving, verifying and the optional English copy."""
        st, job = self.state, self.job
        if job and job.get("status") == "completed" and st.stage == "done":
            return 100
        with_tr = bool(self.cfg and self.cfg.post_translate)
        w_scrape, w_save, w_verify, w_tr = (0.85, 0.04, 0.03, 0.08) if with_tr else (0.93, 0.04, 0.03, 0.0)
        later = STAGE_INDEX[st.stage]
        p = st.scrape_fraction * w_scrape
        if later > STAGE_INDEX["save"] or (st.stage == "save" and st.final_seen):
            p += w_save
        if later > STAGE_INDEX["verify"]:
            p += w_verify
        if st.stage == "done":
            p += w_tr
        return int(min(p, 0.99 if st.stage != "done" else 1.0) * 100)

    def remaining_estimate(self) -> float | None:
        """Rough seconds left for the scraping part (includes the time you spend on CAPTCHAs). Uses this run's
        pace once some data is in, else past jobs. None when unknown or when scraping is over."""
        st = self.state
        if not self.running or not st.total_windows or STAGE_INDEX[st.stage] >= STAGE_INDEX["save"]:
            return None
        f = st.scrape_fraction
        if f >= 0.02:
            return self.elapsed() * (1 - f) / f
        avg, _ = self.store.avg_seconds_per_window()
        return max(avg * st.total_windows - self.elapsed(), 0.0) if avg else None

    # ---------------------------------------------------------------------------------------------- start
    def start(self, cfg: JobConfig) -> None:
        """Raises ValueError with the validation messages if the configuration is not usable."""
        if self.running:
            raise ValueError("A scraping job is already running.")
        errors = cfg.validate()
        if errors:
            raise ValueError("\n".join(errors))
        start, end, windows = cfg.resolve()
        csv_path, json_path = cfg.expected_outputs()

        job_id = datetime.now().strftime("%Y%m%d-%H%M%S")
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        RUN_DIR.mkdir(parents=True, exist_ok=True)
        self._stop_file = RUN_DIR / f"{job_id}.stop"
        self._stop_file.unlink(missing_ok=True)
        log_path = LOG_DIR / f"{job_id}.log"
        self._log = log_path.open("w", encoding="utf-8")

        self.cfg = cfg
        self.state = ProgressState(total_windows=len(windows), csv_path=str(csv_path), json_path=str(json_path))
        self.stop_requested = False
        self.started_at, self.ended_at = time.monotonic(), None
        self.job = {
            "id": job_id,
            "started": datetime.now().isoformat(timespec="seconds"),
            "finished": None,
            "status": "running",
            "period_label": cfg.period_text(),
            "date_from": fmt_dmy(start),
            "date_to": fmt_dmy(end),
            "windows_total": len(windows),
            "windows_done": 0,
            "pub_type": cfg.pub_type,
            "pub_type_label": pub_type_label(cfg.pub_type),
            "district": cfg.district,
            "browser": cfg.browser,
            "records": 0,
            "scrape_seconds": 0,
            "duration_seconds": 0,
            "exit_code": None,
            "csv_path": str(csv_path),
            "json_path": str(json_path),
            "translated_files": [],
            "log_path": str(log_path),
            "command": cfg.display_command(),
            "config": cfg.to_dict(),
            "warnings": [],
            "note": "",
        }
        self.store.add_job(self.job)

        self._proc = ManagedProcess(self)
        self._proc.output.connect(self._on_line)
        self._proc.finished.connect(self._on_scraper_finished)
        argv = [*child_command(SCRAPER, self.store.get("python")), *cfg.cli_args()]
        self._emit_console(f"[app] Job {job_id}: {cfg.display_command()}")
        try:
            self._proc.start(argv, cwd=str(PROJECT_DIR), env=child_env({"MJ_UI_STOP_FILE": str(self._stop_file)}))
        except OSError as e:
            self._emit_console(f"[app] Could not start the scraper: {e}")
            self.state.error = f"Could not start the scraper: {e}"
            self.job_started.emit(self.job)
            self._on_scraper_finished(-1)
            return
        self.job_started.emit(self.job)

    # ------------------------------------------------------------------------------------------- controls
    def skip_window(self) -> bool:
        """The scraper skips the current window when Enter is pressed in its terminal: send exactly that."""
        if not (self._proc and self._proc.running and self.state.waiting_captcha):
            return False
        if self._proc.send_line(""):
            self._emit_console("[app] Skip requested for the current window.")
            return True
        return False

    def stop(self) -> None:
        if not self.running:
            return
        if self.job["status"] == "translating":
            if self._tproc:
                self._translate_queue.clear()
                self._tproc.kill_tree()
            return
        if self.stop_requested or not (self._proc and self._proc.running):
            return  # already stopping, or the scraper has ended and only the quick file check is left
        self.stop_requested = True
        if self._stop_file:
            self._stop_file.touch()
        self.state.phase = "Stopping: saving the records collected so far"
        self._emit_console("[app] Stop requested: the scraper saves what it has, then closes the browser.")
        self.progress.emit()
        QTimer.singleShot(FORCE_STOP_AFTER_S * 1000, self._offer_force_stop)

    def _offer_force_stop(self) -> None:
        if self.running and self.stop_requested and self.job["status"] == "running":
            self.force_stop_available.emit()

    def force_stop(self) -> None:
        if self._proc and self._proc.running:
            self._emit_console("[app] Force stop: ending the scraper, its driver and browser.")
            self.job["note"] = "Force-stopped: the temporary browser profile copy (if any) may remain in %TEMP%."
            self._proc.kill_tree()

    # -------------------------------------------------------------------------------------------- output
    def _emit_console(self, line: str) -> None:
        if self._log:
            self._log.write(line + "\n")
            self._log.flush()
        self.console.emit(line)

    def _on_line(self, line: str) -> None:
        was_waiting = self.state.waiting_captcha
        self._emit_console(line)
        if self.state.feed(line):
            for attr in ("csv_path", "json_path"):  # printed relative to the scraper's working directory
                p = getattr(self.state, attr)
                if p and not Path(p).is_absolute():
                    setattr(self.state, attr, str(PROJECT_DIR / p))
            self.job["windows_done"] = self.state.windows_done
            self.job["records"] = self.state.records
            self.progress.emit()
        if self.state.waiting_captcha != was_waiting:
            self.captcha.emit(self.state.waiting_captcha)

    def _on_scraper_finished(self, code: int) -> None:
        st, job = self.state, self.job
        self.ended_at = time.monotonic()
        if st.waiting_captcha:
            st.waiting_captcha = False
            self.captcha.emit(False)
        job["exit_code"] = code
        job["scrape_seconds"] = round(self.elapsed(), 1)
        job["windows_done"] = st.windows_done
        job["records"] = st.records
        job["csv_path"] = st.csv_path or job["csv_path"]
        job["json_path"] = st.json_path or job["json_path"]
        job["warnings"] = list(st.warnings)
        # The final status is applied in _finish(); until then the job stays "running" (verify / translate).
        if code == 0:
            self._final_status = "completed"
        elif code in (1, 130) and (st.final_seen or self.stop_requested or st.browser_closed or st.stopped_by_user):
            self._final_status = "interrupted"
            if self.stop_requested:
                job["note"] = job["note"] or "Stopped from the app."
            elif st.browser_closed:
                job["note"] = job["note"] or "The browser window was closed."
        else:
            self._final_status = "failed"
            job["note"] = job["note"] or st.error or f"The scraper exited with code {code}."
        self._emit_console(f"[app] Scraper finished with exit code {code} ({self._final_status}).")

        if any(p and Path(p).is_file() for p in (job["csv_path"], job["json_path"])):
            self._verify()
        else:
            self._after_verify()

    # --------------------------------------------------------------------------------- organize / verify
    def _verify(self) -> None:
        st, job = self.state, self.job
        st.stage, st.phase = "verify", "Organizing and verifying the output files"
        self._emit_console("[app] Reading back the CSV and JSON files to verify them...")
        self.progress.emit()
        self._task = BackgroundTask(self)
        self._task.done.connect(self._on_verified)
        self._task.start(summarize, job["csv_path"], job["json_path"], st.records if st.final_seen else None)

    def _on_verified(self, summary: dict | None, error: Exception | None) -> None:
        job = self.job
        if error is not None:
            job["warnings"].append(f"The output files could not be verified: {error}")
            self._emit_console(f"[app] Verification failed: {error}")
        else:
            job["summary"] = summary
            job["warnings"] += summary.get("issues", [])
            self._emit_console("[app] Output verified." if summary.get("ok") else "[app] Output checked, with issues:")
            for line in summary_lines(summary):
                self._emit_console("[app]   " + line)
        self.store.update_job(job)
        self._after_verify()

    def _after_verify(self) -> None:
        st, job, cfg = self.state, self.job, self.cfg
        if cfg and cfg.post_translate and job["records"] and not self.stop_requested and self._final_status != "failed":
            self._translate_queue = [Path(p) for p in (job["csv_path"], job["json_path"]) if p and Path(p).is_file()]
            if self._translate_queue:
                job["status"] = "translating"
                st.stage, st.phase = "translate", "Creating the English copy (translate_output.py)"
                self.store.update_job(job)
                self.progress.emit()
                self._next_translation()
                return
        self._finish()

    # ---------------------------------------------------------------------------------- post translation
    def _next_translation(self) -> None:
        if not self._translate_queue:
            self._finish()
            return
        src = self._translate_queue.pop(0)
        argv = [*child_command(TRANSLATOR, self.store.get("python"), via_runner=False), str(src)]
        if self.cfg.post_translate_content:
            argv.append("--content")
        self._emit_console(f"[app] Translating {src.name}...")
        self._tproc = ManagedProcess(self)
        self._tproc.output.connect(self._on_translate_line)
        self._tproc.finished.connect(self._on_translate_finished)
        try:
            self._tproc.start(argv, cwd=str(PROJECT_DIR), env=child_env())
        except OSError as e:
            self._emit_console(f"[app] Could not start the translation: {e}")
            self._translate_queue.clear()
            self._next_translation()

    def _on_translate_line(self, line: str) -> None:
        self._emit_console("[translate] " + line)
        if m := RE_TRANSLATED.match(line.strip()):
            self.job["translated_files"].append(m.group(2).strip())

    def _on_translate_finished(self, code: int) -> None:
        if code != 0:
            self.job["warnings"].append(f"translate_output.py exited with code {code}; see the log.")
        self._next_translation()

    # ------------------------------------------------------------------------------------------- finish
    def _finish(self) -> None:
        job = self.job
        job["status"] = self._final_status
        job["finished"] = datetime.now().isoformat(timespec="seconds")
        job["duration_seconds"] = round(time.monotonic() - self.started_at, 1)
        self.state.stage = "done"
        self.state.phase = {"completed": "Completed", "interrupted": "Stopped (partial results saved)",
                            "failed": "Failed"}.get(job["status"], job["status"])
        self.store.update_job(job)
        if self._log:
            self._log.close()
            self._log = None
        if self._stop_file:
            self._stop_file.unlink(missing_ok=True)
        self.progress.emit()
        self.job_finished.emit(job)

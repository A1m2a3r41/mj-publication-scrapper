"""Scraping jobs: create, run, control and record them.

A job runs the unmodified scraper (mj_search_selenium.py, through mj_ui/child_runner.py) as a separate process,
one "segment" at a time. A normal job is one segment (the whole period); a retry job has one segment per range
of windows to redo. The scraper's console output is parsed into structured state (mj_ui.progress for stages,
windows.py for the per-window audit) and pushed to WebSocket subscribers.

Only one job runs at a time: the CAPTCHA needs a person at the browser, and two scrapers would compete for it.
That is enforced in memory and with a lock file (so a second dashboard instance cannot start a scraper either).
"""
from __future__ import annotations

import asyncio
import json
import os
import secrets
import threading
import time
from collections import deque
from datetime import date, datetime, timedelta
from pathlib import Path

from mj_ui.bridge import SITE_RESULT_LIMIT, JobConfig, pub_type_label, python_executable
from mj_ui.output_check import parse_date, summarize
from mj_ui.progress import RE_TRANSLATED, STAGE_INDEX, STAGES, ProgressState

from . import paths, records as rec
from .estimate import estimate
from .process import ChildProcess, child_env, pid_alive
from .schemas import JobRequest
from .store import make_store
from .terminal import terminal
from .windows import COMPLETE, INCOMPLETE, WindowTracker, counts, new_windows

FINAL = ("completed", "incomplete", "interrupted", "failed")
FORCE_STOP_AFTER_S = 20
LOG_TAIL = 20000  # lines of a job's log the page receives (the whole log, except for huge ones)
PUSH_INTERVAL_S = 0.4
SAVE_INTERVAL_S = 2.0


class JobError(Exception):
    def __init__(self, message: str, status: int = 400, errors: list[str] | None = None) -> None:
        super().__init__(message)
        self.status, self.errors = status, errors or [message]


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


class Run:
    """Runtime state of the running job (not persisted)."""

    def __init__(self, job: dict) -> None:
        self.job = job
        self.proc: ChildProcess | None = None
        self.state = ProgressState()
        self.tracker = WindowTracker(job["windows"])
        self.exit: asyncio.Future | None = None
        self.log = open(job["log_path"], "a", encoding="utf-8")
        self.tail: deque[str] = deque(maxlen=LOG_TAIL)
        self.pending_lines: list[str] = []
        self.line_no = 0  # lines logged so far: each pushed batch says where it starts, so none is shown twice
        self.stop_file = paths.RUN_DIR / f"{job['id']}.stop"
        self.pause_file = paths.RUN_DIR / f"{job['id']}.pause"
        self.t0 = time.monotonic()
        self.paused_since: float | None = None
        self.paused_total = 0.0
        self.stop_requested_at: float | None = None
        self.dirty = True
        self.task: asyncio.Task | None = None

    def active_seconds(self) -> float:
        paused = self.paused_total + (time.monotonic() - self.paused_since if self.paused_since else 0)
        return max(time.monotonic() - self.t0 - paused, 0.0)


class JobManager:
    def __init__(self, store=None) -> None:
        self.store = store  # created at startup unless given (mj_web/__main__.py opens it first to fail fast)
        self.jobs: list[dict] = []
        self.run: Run | None = None
        self.loop: asyncio.AbstractEventLoop | None = None
        self._loop_thread: int | None = None
        self.subscribers: dict[str, set[asyncio.Queue]] = {}
        self._last_save = 0.0
        self._pusher: asyncio.Task | None = None
        self._backfill: asyncio.Task | None = None
        self._create_lock = asyncio.Lock()

    # ------------------------------------------------------------------------------------------- lifecycle
    async def startup(self) -> None:
        paths.ensure_dirs()
        self.loop = asyncio.get_running_loop()
        self._loop_thread = threading.get_ident()
        if self.store is None:
            self.store = make_store()
        self.jobs = self.store.load_jobs()
        changed = False
        for job in self.jobs:  # jobs finished "incomplete" only because windows hit the site's cap are complete now
            if job.get("status") == "incomplete" and job.get("windows"):
                self._refresh_counts(job)
                if job["window_counts"]["complete"] == job["window_counts"]["total"]:
                    job.update(status="completed", phase="All windows complete", percent=100)
                    changed = True
        for job in self.jobs:  # a job still marked active belongs to a dashboard that ended mid-run
            if job.get("status") not in FINAL:
                tracker = WindowTracker(job.get("windows") or [])
                tracker.current = next((w for w in job.get("windows") or [] if w["status"] in ("captcha", "scraping")),
                                       None)
                tracker.finalize(time.time())
                job.update(status="interrupted", stage="done", ended_at=job.get("ended_at") or now_iso(),
                           note=(job.get("note") or "") + " The dashboard was closed while this job was running.")
                self._refresh_counts(job)
                changed = True
        if changed:
            self.store.save_jobs(self.jobs)
        lock = paths.RUN_DIR / "active.lock"
        if lock.exists():
            info = _read_lock(lock)
            if not pid_alive(int(info.get("pid", 0))):
                lock.unlink(missing_ok=True)
        self._pusher = asyncio.create_task(self._push_loop())
        if self.store.stores_records:
            self._backfill = asyncio.create_task(self._backfill_records())

    async def shutdown(self) -> None:
        run = self.run
        if run and run.proc and run.proc.running:  # stop gracefully so the files are saved
            run.stop_file.touch()
            for _ in range(60):
                if not run.proc.running:
                    break
                await asyncio.sleep(0.25)
            run.proc.kill_tree()
        if self._pusher:
            self._pusher.cancel()
        if self._backfill:
            self._backfill.cancel()
        self._save(force=True)
        await asyncio.to_thread(self.store.close)

    # --------------------------------------------------------------------------------------------- queries
    def get(self, job_id: str) -> dict:
        job = next((j for j in self.jobs if j["id"] == job_id), None)
        if job is None:
            raise JobError("No such job.", 404)
        return job

    def active_job(self) -> dict | None:
        return self.run.job if self.run else None

    def public(self, job: dict) -> dict:
        """The job as the API shows it, with live figures when it is running."""
        out = {k: v for k, v in job.items() if not k.startswith("_")}
        run = self.run if self.run and self.run.job is job else None
        out["running"] = run is not None
        out["stages"] = [{"key": k, "label": label} for k, label in STAGES
                         if k != "translate" or job["request"].get("translate") or job["request"].get("translate_content")]
        if run:
            st = run.state
            out["elapsed_seconds"] = round(time.monotonic() - run.t0, 1)
            out["active_seconds"] = round(run.active_seconds(), 1)
            out["page"], out["page_rows"], out["row"] = st.page, st.page_rows, st.row
            out["window_records"] = st.window_records
            out["percent"] = self._percent(run)
            out["eta_seconds"] = self._eta(run)
            out["force_stop_available"] = bool(run.stop_requested_at and
                                               time.monotonic() - run.stop_requested_at > FORCE_STOP_AFTER_S
                                               and run.proc and run.proc.running)
        else:
            # finished: share of the windows read completely, so only a complete job ever shows 100
            c = job.get("window_counts") or {}
            out["percent"] = (100 if job["status"] == "completed"
                              else int(100 * c.get("complete", 0) / c["total"]) if c.get("total") else 0)
            out["eta_seconds"] = None
            out["force_stop_available"] = False
        return out

    def stats(self) -> dict:
        jobs = self.jobs
        return {
            "total_jobs": len(jobs),
            "running_jobs": sum(j["status"] not in FINAL for j in jobs),
            "records": sum(int(j.get("records") or 0) for j in jobs),
            "completed_jobs": sum(j["status"] == "completed" for j in jobs),
            "incomplete_jobs": sum(j["status"] == "incomplete" for j in jobs),
            "failed_jobs": sum(j["status"] in ("failed", "interrupted") for j in jobs),
            "active_job_id": self.run.job["id"] if self.run else None,
        }

    def preview(self, req: JobRequest) -> dict:
        cfg = req.to_config()
        errors = cfg.validate()
        out: dict = {"errors": errors, "period_label": req.period_label(),
                     "category_label": pub_type_label(req.pub_type)}
        if errors:
            return out
        start, end, windows = cfg.resolve()
        filtered = bool(req.district or req.nipc or req.entity)
        out.update(date_from=start.isoformat(), date_to=end.isoformat(), total_days=(end - start).days + 1,
                   windows=[{"date_from": a.isoformat(), "date_to": b.isoformat()} for a, b in windows],
                   estimate=estimate(windows, req.pub_type, filtered, self.jobs),
                   command=cfg.display_command())
        return out

    # ---------------------------------------------------------------------------------------------- create
    async def create(self, req: JobRequest, parent: dict | None = None, segments: list[dict] | None = None) -> dict:
        async with self._create_lock:  # two requests arriving together cannot both start a scraper
            if req.client_request_id:
                dup = next((j for j in self.jobs if j.get("client_request_id") == req.client_request_id), None)
                if dup:
                    return dup  # the same request sent twice (double click, retry after a network error)
            if self.run:
                raise JobError(f"Job {self.run.job['id']} is still running. Stop it or wait for it to finish.", 409)
            lock = paths.RUN_DIR / "active.lock"
            info = _read_lock(lock) if lock.exists() else {}
            if info and info.get("pid") != os.getpid() and pid_alive(int(info.get("pid", 0))):
                raise JobError("Another dashboard instance is running a scraping job on this computer.", 409)

            base = req.to_config()
            errors = base.validate()
            if errors:
                raise JobError("The configuration is not valid.", 422, errors)
            if segments is None:
                start, end, _ = base.resolve()
                segments = [{"date_from": start.isoformat(), "date_to": end.isoformat(),
                             "window_days": req.window_days}]

            job_id = datetime.now().strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(2)
            out_dir = paths.OUTPUT_ROOT / job_id
            out_dir.mkdir(parents=True, exist_ok=True)
            windows: list[dict] = []
            for si, seg in enumerate(segments):
                cfg = self._segment_config(req, seg, out_dir)
                s, e, ranges = cfg.resolve()
                seg.update(csv="" if cfg.json_only else str(out_dir / f"publications_{s:%Y%m%d}_{e:%Y%m%d}.csv"),
                           json=str(out_dir / f"publications_{s:%Y%m%d}_{e:%Y%m%d}.json"),
                           command=cfg.display_command(), exit_code=None, status="pending")
                windows += new_windows(ranges, si, len(windows))
            all_from = min(s["date_from"] for s in segments)
            all_to = max(s["date_to"] for s in segments)
            job = {
                "id": job_id, "parent_id": parent["id"] if parent else None,
                "kind": "retry" if parent else "job",
                "client_request_id": req.client_request_id,
                "created_at": now_iso(), "started_at": None, "ended_at": None,
                "status": "running", "stage": "prepare", "phase": "Starting",
                "request": req.model_dump(mode="json", exclude={"client_request_id"}),
                "period_label": req.period_label() if not parent else "Retry of " + parent["id"],
                "category_label": pub_type_label(req.pub_type),
                "area_label": req.district or "All Portugal",
                "date_from": all_from, "date_to": all_to,
                "segments": segments, "windows": windows, "window_counts": counts(windows),
                "records": 0, "warnings": [], "error": "", "note": "",
                "waiting_captcha": False, "captcha_pending": len(windows), "current_window": None,
                "paused": False, "pause_requested": False, "stop_requested": False,
                "summary": None, "translated_files": [], "percent": 0,
                "out_dir": str(out_dir), "log_path": str(paths.LOG_DIR / f"{job_id}.log"),
                "duration_seconds": None, "active_seconds": None,
            }
            self.jobs.insert(0, job)
            _write_lock(lock, job_id)
            self.run = Run(job)
            self._save(force=True)
            self.run.task = asyncio.create_task(self._execute(self.run, req))
            return job

    async def retry(self, job_id: str, mode: str = "incomplete") -> dict:
        """New job redoing the windows that are not complete (or the whole job). Windows that hit the site's
        result cap are redone one day at a time."""
        job = self.get(job_id)
        if job["status"] not in FINAL:
            raise JobError("This job is still running.", 409)
        req = JobRequest(**job["request"])
        if mode == "all":
            segments = [{k: seg[k] for k in ("date_from", "date_to", "window_days")} for seg in job["segments"]]
            return await self.create(req, parent=job, segments=segments)
        todo = [w for w in job["windows"] if w["status"] == "capped"] if mode == "capped" else \
            [w for w in job["windows"] if w["status"] in INCOMPLETE]
        if not todo:
            raise JobError("There is no window of this job to search again." if mode == "capped"
                           else "Every window of this job is complete: there is nothing to retry.", 409)
        segments: list[dict] = []
        for w in todo:
            size = 1 if w["status"] == "capped" else int(job["segments"][w["segment"]]["window_days"])
            last = segments[-1] if segments else None
            if (last and last["window_days"] == size and
                    date.fromisoformat(last["date_to"]) + timedelta(days=1) == date.fromisoformat(w["date_from"])):
                last["date_to"] = w["date_to"]  # contiguous: one segment, one browser session
            else:
                segments.append({"date_from": w["date_from"], "date_to": w["date_to"], "window_days": size})
        return await self.create(req, parent=job, segments=segments)

    def delete(self, job_id: str, delete_files: bool = False) -> None:
        job = self.get(job_id)
        if self.run and self.run.job is job:
            raise JobError("A running job cannot be removed. Stop it first.", 409)
        self.jobs.remove(job)
        if delete_files:
            for p in Path(job["out_dir"]).glob("*"):
                if p.is_file():
                    p.unlink(missing_ok=True)
            for p in (Path(job["out_dir"]) / "debug").glob("*"):
                p.unlink(missing_ok=True)
            for d in (Path(job["out_dir"]) / "debug", Path(job["out_dir"])):
                try:
                    d.rmdir()
                except OSError:
                    pass
            Path(job["log_path"]).unlink(missing_ok=True)
        self.store.delete_job(job_id)
        if delete_files:  # its records too, unless another job found them as well
            self.store.delete_orphan_records()
        self._save(force=True)

    def _segment_config(self, req: JobRequest, seg: dict, out_dir: Path) -> JobConfig:
        cfg = req.to_config(out_dir=str(out_dir))
        # with a database the scraper's file is only a temporary copy: one JSON, written record by record
        cfg.json_only = bool(self.store and self.store.stores_records)
        cfg.period_mode, cfg.date_from, cfg.date_to = "custom", seg["date_from"], seg["date_to"]
        cfg.window_days = int(seg["window_days"])
        return cfg

    # ---------------------------------------------------------------------------------------------- control
    def _run_for(self, job_id: str) -> Run:
        run = self.run
        if not run or run.job["id"] != job_id:
            self.get(job_id)
            raise JobError("This job is not running.", 409)
        return run

    def pause(self, job_id: str) -> dict:
        run = self._run_for(job_id)
        job = run.job
        if job["stop_requested"]:
            raise JobError("The job is stopping.", 409)
        if not (run.proc and run.proc.running) or STAGE_INDEX[run.state.stage] >= STAGE_INDEX["save"]:
            raise JobError("Scraping is over; the job is finishing and cannot be paused now.", 409)
        run.pause_file.touch()
        job["pause_requested"] = True
        self._log(run, "[dashboard] Pause requested: the scraper pauses at the next safe point "
                       "(between two publications, or before the next search window).")
        self._changed(run, persist=True)
        return job

    def resume(self, job_id: str) -> dict:
        run = self._run_for(job_id)
        run.pause_file.unlink(missing_ok=True)
        if run.job["pause_requested"]:
            run.job["pause_requested"] = False
            self._log(run, "[dashboard] Resume requested.")
        self._changed(run, persist=True)
        return run.job

    def stop(self, job_id: str) -> dict:
        run = self._run_for(job_id)
        job = run.job
        if job["stop_requested"]:
            return job
        job["stop_requested"] = True
        run.stop_requested_at = time.monotonic()
        if job["status"] == "translating" and run.proc:
            run.proc.kill_tree()  # the English copy is optional; the scraped files are complete already
        else:
            run.stop_file.touch()  # -> KeyboardInterrupt in the scraper: it saves, quits the browser, exits
            run.pause_file.unlink(missing_ok=True)
        run.state.phase = "Stopping: saving the records collected so far"
        self._log(run, "[dashboard] Stop requested: the scraper saves what it has and closes the browser.")
        self._changed(run, persist=True)
        return job

    def force_stop(self, job_id: str) -> dict:
        run = self._run_for(job_id)
        if run.proc and run.proc.running:
            self._log(run, "[dashboard] Force stop: ending the scraper, its driver and the browser.")
            run.job["note"] = "Force-stopped. The records written before that are kept."
            run.proc.kill_tree()
        return run.job

    def skip_window(self, job_id: str) -> dict:
        run = self._run_for(job_id)
        if not run.state.waiting_captcha or not run.proc or not run.proc.send_line(""):
            raise JobError("Skipping is possible only while the scraper waits for the CAPTCHA.", 409)
        self._log(run, "[dashboard] Skip requested for the current window.")
        return run.job

    def log_tail(self, job_id: str, lines: int = LOG_TAIL) -> list[str]:
        return self.log_window(job_id, lines)[1]

    def log_window(self, job_id: str, lines: int = LOG_TAIL) -> tuple[int, list[str]]:
        """(number of the first line returned, the last `lines` lines of the job's log)."""
        job = self.get(job_id)
        run = self.run
        if run and run.job is job:
            out = list(run.tail)[-lines:]
            return run.line_no - len(out), out
        total = 0
        tail: deque[str] = deque(maxlen=lines)
        try:
            with open(job["log_path"], encoding="utf-8", errors="replace") as f:
                for ln in f:
                    total += 1
                    tail.append(ln.rstrip("\n"))
        except OSError:
            return 0, []
        return total - len(tail), list(tail)

    # -------------------------------------------------------------------------------------------- execution
    async def _execute(self, run: Run, req: JobRequest) -> None:
        job = run.job
        job["started_at"] = now_iso()
        try:
            for si, seg in enumerate(job["segments"]):
                if job["stop_requested"]:
                    break
                ok = await self._run_segment(run, req, si, seg)
                if not ok:
                    break
            run.tracker.finalize(time.time())
            self._refresh_counts(job)
            await self._verify(run)
            if self._wants_translation(job, req):
                await self._translate(run, req)
        except Exception as e:  # never leave a job "running" because of a bug here
            job["error"] = job["error"] or f"Dashboard error: {type(e).__name__}: {e}"
            self._log(run, f"[dashboard] {job['error']}")
            if run.proc:
                run.proc.kill_tree()
        finally:
            self._finish(run)
            await self._import_records(job)

    async def _run_segment(self, run: Run, req: JobRequest, si: int, seg: dict) -> bool:
        job = run.job
        cfg = self._segment_config(req, seg, Path(job["out_dir"]))
        run.state = ProgressState()
        run.tracker.begin_segment(si)
        run.exit = self.loop.create_future()
        run.stop_file.unlink(missing_ok=True)
        run.proc = ChildProcess(self.loop, lambda line: self._on_line(run, line),
                                lambda code: run.exit.done() or run.exit.set_result(code))
        argv = [python_executable(), "-u", str(paths.CHILD_RUNNER), str(paths.SCRAPER), *cfg.cli_args()]
        label = f" (segment {si + 1}/{len(job['segments'])})" if len(job["segments"]) > 1 else ""
        self._log(run, f"[dashboard] Starting the scraper{label}: {cfg.display_command()}")
        seg["status"] = "running"
        try:
            run.proc.start(argv, cwd=str(paths.PROJECT_DIR),
                           env=child_env({"MJ_UI_STOP_FILE": str(run.stop_file),
                                          "MJ_PAUSE_FILE": str(run.pause_file)}))
        except OSError as e:
            job["error"] = f"Could not start the scraper: {e}"
            seg.update(status="failed", exit_code=-1)
            return False
        code = await run.exit
        run.pause_file.unlink(missing_ok=True)
        self._set_paused(run, False)
        st = run.state
        seg["exit_code"] = code
        for key, attr in (("csv", "csv_path"), ("json", "json_path")):
            p = getattr(st, attr)
            if p:
                seg[key] = str(p if Path(p).is_absolute() else paths.PROJECT_DIR / p)
        if code == 0:
            seg["status"] = "completed"
        elif code in (1, 130) and (st.final_seen or st.stopped_by_user or st.browser_closed or job["stop_requested"]):
            seg["status"] = "stopped" if (st.stopped_by_user or job["stop_requested"] or st.browser_closed) \
                else "completed"
        else:
            seg["status"] = "failed"
            job["error"] = job["error"] or st.error or f"The scraper exited with code {code}."
        if st.browser_closed:
            job["note"] = job["note"] or "The browser window was closed."
        self._log(run, f"[dashboard] Scraper exited with code {code}.")
        run.tracker.interrupt(time.time(), "The scraper ended")
        self._refresh_counts(job)
        self._changed(run, persist=True)
        return seg["status"] == "completed"

    def _on_line(self, run: Run, line: str) -> None:
        if self.run is not run:  # a late line after the job ended
            return
        job, st = run.job, run.state
        self._log(run, line)
        s = line.strip()
        if s.startswith("Paused at a safe point"):
            self._set_paused(run, True)
        elif s == "Resumed.":
            self._set_paused(run, False)
        st.feed(line)
        run.tracker.feed(line, time.time())
        job["stage"], job["phase"] = st.stage, st.phase
        if job["paused"]:
            job["phase"] = "Paused at a safe point. Press Resume to continue."
        job["waiting_captcha"] = st.waiting_captcha
        # capped windows get one clearer warning (with dates and the Retry hint) when the output is verified
        job["warnings"] = list(dict.fromkeys(job["warnings"] + [w for w in st.warnings if "result limit" not in w]))
        if st.error:
            job["error"] = st.error
        self._refresh_counts(job)
        self._changed(run)

    def _set_paused(self, run: Run, paused: bool) -> None:
        job = run.job
        if paused and not job["paused"]:
            run.paused_since = time.monotonic()
            job.update(paused=True, status="paused")
        elif not paused and job["paused"]:
            run.paused_total += time.monotonic() - (run.paused_since or time.monotonic())
            run.paused_since = None
            job.update(paused=False, status="running", pause_requested=False)
        self._changed(run, persist=True)

    def _refresh_counts(self, job: dict) -> None:
        ws = job.get("windows") or []
        job["window_counts"] = counts(ws)
        job["records"] = sum(w["records"] for w in ws)
        cur = next((w for w in ws if w["status"] in ("captcha", "scraping")), None)
        job["current_window"] = cur["index"] if cur else None
        job["captcha_pending"] = sum(w["status"] in ("pending", "captcha") for w in ws)

    # ------------------------------------------------------------------------------------- verify/translate
    async def _verify(self, run: Run) -> None:
        job = run.job
        files = [s for s in job["segments"] if Path(s.get("csv") or "").is_file() or Path(s.get("json") or "").is_file()]
        if not files:
            return
        run.state.stage, run.state.phase = "verify", "Organizing and verifying the output files"
        job["stage"], job["phase"] = "verify", run.state.phase
        self._log(run, "[dashboard] Reading back the output file(s) to verify them...")
        self._changed(run, persist=True)
        summaries = []
        for seg in files:
            reported = sum(w["records"] for w in job["windows"] if w["segment"] == job["segments"].index(seg))
            s = await asyncio.to_thread(summarize, seg.get("csv") or "", seg.get("json") or "", reported)
            summaries.append(s)
            job["warnings"] = list(dict.fromkeys(job["warnings"] + s.get("issues", [])))
        job["summary"] = _merge_summaries(summaries)
        for w in job["windows"]:
            if w["status"] == "capped":
                msg = (f"Window {w['date_from']} → {w['date_to']} returned exactly {SITE_RESULT_LIMIT} results, the "
                       "most the site shows per search. Everything it showed was read; more publications may exist "
                       "beyond it. Optional: search that window one day at a time.")
                if msg not in job["warnings"]:
                    job["warnings"].append(msg)
        self._log(run, f"[dashboard] Output verified: {job['summary'].get('records', 0)} record(s) in "
                       f"{len(job['summary'].get('files') or [])} file(s).")

    @staticmethod
    def _wants_translation(job: dict, req: JobRequest) -> bool:
        return bool((req.translate or req.translate_content) and job["records"] and not job["stop_requested"]
                    and not job["error"])

    async def _translate(self, run: Run, req: JobRequest) -> None:
        job = run.job
        job["status"] = "translating"
        run.state.stage, run.state.phase = "translate", "Creating the English copy"
        job["stage"], job["phase"] = "translate", run.state.phase
        self._changed(run, persist=True)
        for seg in job["segments"]:
            for key in ("csv", "json"):
                src = Path(seg.get(key) or "")
                if not src.is_file() or job["stop_requested"]:
                    continue
                argv = [python_executable(), "-u", str(paths.TRANSLATOR), str(src)]
                if req.translate_content:
                    argv.append("--content")
                run.exit = self.loop.create_future()

                def on_line(line: str) -> None:
                    self._log(run, "[translate] " + line)
                    if m := RE_TRANSLATED.match(line.strip()):
                        job["translated_files"].append(m.group(2).strip())
                    self._changed(run)

                run.proc = ChildProcess(self.loop, on_line, lambda code: run.exit.done() or run.exit.set_result(code))
                run.proc.start(argv, cwd=str(paths.PROJECT_DIR), env=child_env())
                code = await run.exit
                if code != 0:
                    job["warnings"].append(f"The English copy of {src.name} could not be created (exit code {code}); "
                                           "the Portuguese file is complete.")

    def _finish(self, run: Run) -> None:
        job = run.job
        c = job["window_counts"]
        failed_segment = any(s["status"] == "failed" for s in job["segments"])
        if failed_segment and not job["records"]:
            status = "failed"
        elif job["stop_requested"] or any(s["status"] in ("stopped", "failed") for s in job["segments"]):
            status = "interrupted"
        elif c["complete"] == c["total"]:
            status = "completed"  # capped windows count: they were read as far as the site allows (see warnings)
        else:
            status = "incomplete"  # every window ran, but some were skipped or stopped early: never shown as complete
        job.update(status=status, stage="done", ended_at=now_iso(), waiting_captcha=False, paused=False,
                   pause_requested=False, active_seconds=round(run.active_seconds(), 1),
                   duration_seconds=round(time.monotonic() - run.t0, 1),
                   percent=100 if status in ("completed", "incomplete") else self._percent(run))
        job["phase"] = {"completed": "All windows complete", "incomplete": "Finished, with incomplete windows",
                        "interrupted": "Stopped; the records collected so far are saved",
                        "failed": "Failed"}[status]
        self._log(run, f"[dashboard] Job {status}: {job['records']} record(s); windows complete "
                       f"{c['complete']}/{c['total']}.")
        for f in (run.stop_file, run.pause_file, paths.RUN_DIR / "active.lock"):
            f.unlink(missing_ok=True)
        run.log.close()
        self.run = None
        self._save(force=True)
        lines, run.pending_lines = run.pending_lines, []  # the last lines go out with the final state
        self._publish(job, lines, run.line_no - len(lines))

    # ---------------------------------------------------------------------------------------------- database
    async def _import_records(self, job: dict) -> None:
        """With PostgreSQL: store a finished job's records (and English copy) in the database, then delete the
        scraper's files, which were only a temporary copy. Every record is stored once (a publication found by
        an earlier job is reused). The files are deleted only after the database holds every row; if storing
        fails they stay, and the next start tries again."""
        if (not self.store.stores_records or job.get("status") not in FINAL or job not in self.jobs
                or job.get("records_cleared_at")):
            return
        try:
            if not job.get("records_db"):
                parts = await asyncio.to_thread(rec.file_parts, job)
                if not parts:
                    return  # no output files: nothing was scraped, or they are already gone
                info = {"imported_at": now_iso(), "count": sum(len(rows) for _, rows, _ in parts),
                        "langs": ["pt"] + (["en"] if any(en is not None for _, _, en in parts) else [])}
                stats = await asyncio.to_thread(self.store.import_job_records, {**job, "records_db": info}, parts)
                info.update(new=stats["new"], already_stored=stats["already_stored"], repeated=stats["repeated"])
                if job not in self.jobs:
                    return
                job["records_db"] = info
                self._save(force=True)
                if info["count"]:
                    self._note(job, f"[dashboard] Stored {info['count']} record(s) in the database: {info['new']} new, "
                                    f"{info['already_stored']} already stored by earlier jobs, {info['repeated']} "
                                    "repeated within this job (the site listed them on several pages; kept once).")
                else:
                    self._note(job, "[dashboard] No records were collected, so nothing was stored in the database.")
            removed = await asyncio.to_thread(self._remove_data_files, job)
            if removed:
                job["files_removed_at"] = now_iso()
                self._save(force=True)
                self._note(job, f"[dashboard] Removed {removed} temporary file(s); the records are kept in the "
                                "database (export them from the job page or Extracted Records).")
            self._publish(job)
        except Exception as e:  # the files are still there; the next start tries again
            msg = f"[dashboard] Could not store the records in the database ({type(e).__name__}: {e}); " \
                  "the files are kept and storing is retried at the next start."
            self._note(job, msg)

    def _remove_data_files(self, job: dict) -> int:
        """Delete a stored job's CSV/JSON files (and English copies), once the database is confirmed to hold
        every record. The job folder goes too if nothing else (e.g. debug pages) is left in it."""
        files = rec.data_files(job)
        if not files:
            return 0
        if self.store.job_record_count(job["id"]) != int(job["records_db"].get("count", -1)):
            return 0  # never delete what the database does not fully hold
        removed = 0
        for f in files:
            try:
                f.unlink()
                removed += 1
            except OSError:
                pass
        try:
            Path(job["out_dir"]).rmdir()
        except OSError:
            pass
        return removed

    def clear_all_records(self) -> dict:
        """Delete every extracted record: the database's publications and every job's data files (CSV/JSON and
        English copies). Jobs, their logs and figures stay in the history, marked as cleared. Refused while a
        job runs."""
        if self.run:
            raise JobError("A job is running. Stop it (or wait for it to finish) before clearing the records.", 409)
        publications = self.store.clear_records()
        files = 0
        when = now_iso()
        for job in self.jobs:
            if job.get("status") not in FINAL:
                continue
            had = bool(job.get("records_db")) or bool(rec.data_files(job))
            for f in rec.data_files(job):
                try:
                    f.unlink()
                    files += 1
                except OSError:
                    pass
            try:
                Path(job["out_dir"]).rmdir()
            except OSError:
                pass
            if had or job.get("records"):
                job["records_db"] = None
                job["records_cleared_at"] = when
                self._note(job, f"[dashboard] Every extracted record was cleared ({when}); this job's records are gone.")
        rec.clear_caches()
        self._save(force=True)
        for job in self.jobs:
            self._publish(job)
        return {"publications": publications, "files": files, "cleared_at": when}

    def _note(self, job: dict, line: str) -> None:
        """A line in a finished job's log (and the terminal), also shown at once on its open page."""
        try:
            with open(job["log_path"], "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except OSError:
            pass
        terminal.write(job["id"], line)
        self._send(job["id"], {"type": "log", "lines": [line]})

    async def _backfill_records(self) -> None:
        """At startup: store the records of finished jobs that are not in the database yet (jobs from before the
        database was set up, or whose storing failed), and remove files of stored jobs that are still there."""
        for job in [j for j in self.jobs if j.get("status") in FINAL and not j.get("records_cleared_at")]:
            if not job.get("records_db") or rec.data_files(job):
                await self._import_records(job)
            elif "repeated" not in job["records_db"]:  # stored before repeats were counted separately
                s = await asyncio.to_thread(self.store.job_record_stats, job["id"])
                job["records_db"].update(new=s["new"], already_stored=s["already_stored"], repeated=s["repeated"])
                self._save(force=True)

    # ----------------------------------------------------------------------------------------- progress math
    def _percent(self, run: Run) -> int:
        job, st = run.job, run.state
        c = job["window_counts"]
        total = max(c["total"], 1)
        frac = c["finished"]
        if st.stage == "scrape":
            frac += min(st.window_records / SITE_RESULT_LIMIT, 0.99)
        with_tr = bool(job["request"].get("translate") or job["request"].get("translate_content"))
        w_scrape, w_save, w_verify = (0.85, 0.04, 0.03) if with_tr else (0.93, 0.04, 0.03)
        p = min(frac / total, 1.0) * w_scrape
        idx = STAGE_INDEX.get(job["stage"], 0)
        if idx > STAGE_INDEX["save"] or (job["stage"] == "save" and st.final_seen):
            p += w_save
        if idx > STAGE_INDEX["verify"]:
            p += w_verify
        return int(min(p, 0.99) * 100)

    def _eta(self, run: Run) -> float | None:
        job, st = run.job, run.state
        if STAGE_INDEX.get(job["stage"], 0) >= STAGE_INDEX["save"]:
            return None
        c = job["window_counts"]
        total = max(c["total"], 1)
        frac = (c["finished"] + (min(st.window_records / SITE_RESULT_LIMIT, 0.99) if st.stage == "scrape" else 0)) / total
        active = run.active_seconds()
        if frac >= 0.02:
            return round(active * (1 - frac) / frac)
        windows = [(date.fromisoformat(w["date_from"]), date.fromisoformat(w["date_to"])) for w in job["windows"]
                   if w["status"] in ("pending", "captcha", "scraping")]
        if not windows:
            return None
        req = job["request"]
        est = estimate(windows, req.get("pub_type", "all"), bool(req.get("district") or req.get("nipc")),
                       [j for j in self.jobs if j is not job])
        return est["expected_seconds"]

    # -------------------------------------------------------------------------------------- events/logging
    def _log(self, run: Run, line: str) -> None:
        try:
            run.log.write(line + "\n")
            run.log.flush()
        except (OSError, ValueError):
            pass
        run.tail.append(line)
        run.pending_lines.append(line)
        run.line_no += 1
        terminal.write(run.job["id"], line)

    def _changed(self, run: Run, persist: bool = False) -> None:
        run.dirty = True
        if persist:
            self._save(force=True)

    def _save(self, force: bool = False) -> None:
        if force or time.monotonic() - self._last_save > SAVE_INTERVAL_S:
            self._last_save = time.monotonic()
            self.store.save_jobs(self.jobs)

    def subscribe(self, key: str) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=500)
        self.subscribers.setdefault(key, set()).add(q)
        return q

    def unsubscribe(self, key: str, q: asyncio.Queue) -> None:
        self.subscribers.get(key, set()).discard(q)

    def _send(self, key: str, msg: dict) -> None:
        if self.loop and threading.get_ident() != self._loop_thread:  # e.g. from an API handler's worker thread
            self.loop.call_soon_threadsafe(self._send, key, msg)
            return
        for q in list(self.subscribers.get(key, ())):
            if q.full():  # a client that stopped reading: drop its oldest message rather than grow forever
                try:
                    q.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            q.put_nowait(msg)

    def _publish(self, job: dict, lines: list[str] | None = None, first_line: int | None = None) -> None:
        snap = self.public(job)
        if lines:
            self._send(job["id"], {"type": "log", "lines": lines, "from": first_line})
        self._send(job["id"], {"type": "job", "job": snap})
        self._send("*", {"type": "job", "job": {k: snap[k] for k in _LIGHT if k in snap}})

    async def _push_loop(self) -> None:
        tick = 0
        while True:
            await asyncio.sleep(PUSH_INTERVAL_S)
            tick += 1
            run = self.run
            if not run:
                continue
            # state changes are pushed at most every PUSH_INTERVAL_S; the clock-driven figures (ETA, force stop)
            # are refreshed every ~2 s even when the scraper is quiet (e.g. waiting for the CAPTCHA)
            if run.dirty or run.pending_lines or tick % 5 == 0:
                lines, run.pending_lines = run.pending_lines, []
                run.dirty = False
                self._publish(run.job, lines, run.line_no - len(lines))
                self._save()


_LIGHT = ("id", "status", "stage", "phase", "percent", "records", "waiting_captcha", "paused", "window_counts",
          "running", "period_label", "category_label", "area_label", "date_from", "date_to", "created_at",
          "ended_at", "duration_seconds", "eta_seconds", "current_window", "captcha_pending", "kind", "parent_id")


def _merge_summaries(summaries: list[dict]) -> dict:
    if len(summaries) == 1:
        return summaries[0]
    out = {"records": sum(s.get("records", 0) for s in summaries),
           "files": [f for s in summaries for f in s.get("files", [])],
           "issues": [i for s in summaries for i in s.get("issues", [])],
           "with_details": sum(s.get("with_details", 0) for s in summaries),
           "with_content": sum(s.get("with_content", 0) for s in summaries),
           "ok": all(s.get("ok") for s in summaries)}
    out["unique_nif"] = sum(s.get("unique_nif", 0) for s in summaries)  # upper bound across segments
    dates = [parse_date(s[k]) for s in summaries for k in ("date_min", "date_max") if s.get(k)]
    dates = [d for d in dates if d]
    out["date_min"] = min(dates).strftime("%d/%m/%Y") if dates else ""
    out["date_max"] = max(dates).strftime("%d/%m/%Y") if dates else ""
    types: dict[str, int] = {}
    for s in summaries:
        for name, n in s.get("top_types", []):
            types[name] = types.get(name, 0) + n
    out["top_types"] = sorted(types.items(), key=lambda kv: -kv[1])[:5]
    return out


def _read_lock(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _write_lock(path: Path, job_id: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"job_id": job_id, "pid": os.getpid(), "since": now_iso()}), encoding="utf-8")

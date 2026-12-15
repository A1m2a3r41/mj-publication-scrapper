"""Echo job logs (and sign-in events) to the terminal the dashboard runs in.

Printing happens on a separate thread: on Windows, selecting text in the console pauses every write to it, and
that must never freeze the dashboard. If the terminal falls far behind, the oldest waiting lines are dropped
(they are still in each job's log file and in the dashboard).
"""
from __future__ import annotations

import queue
import sys
import threading
from datetime import datetime

MAX_WAITING = 20000


class TerminalLog:
    def __init__(self) -> None:
        self.enabled = False
        self._q: queue.Queue[str] = queue.Queue(MAX_WAITING)
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread:
            return
        for stream in (sys.stdout, sys.stderr):  # Portuguese text on a console with a narrow code page
            try:
                stream.reconfigure(errors="replace")
            except (AttributeError, ValueError):
                pass
        self.enabled = True
        self._thread = threading.Thread(target=self._run, name="mj-terminal-log", daemon=True)
        self._thread.start()

    def write(self, source: str, line: str) -> None:
        if not self.enabled:
            return
        text = f"{datetime.now():%H:%M:%S} [{source}] {line}"
        try:
            self._q.put_nowait(text)
        except queue.Full:
            try:
                self._q.get_nowait()
                self._q.put_nowait(text)
            except (queue.Empty, queue.Full):
                pass

    def _run(self) -> None:
        while True:
            text = self._q.get()
            try:
                print(text, flush=True)
            except (OSError, ValueError):
                pass


terminal = TerminalLog()

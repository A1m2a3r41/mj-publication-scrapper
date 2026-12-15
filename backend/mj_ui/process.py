"""Child process with live output: subprocess.Popen (argument list, no shell) plus a reader thread that hands
each output line to the Qt event loop, so the window never freezes."""
from __future__ import annotations

import os
import subprocess
import threading

from PySide6.QtCore import QObject, Signal


class BackgroundTask(QObject):
    """Run a function in a worker thread and deliver its result (or exception) on the Qt event loop."""
    done = Signal(object, object)  # result, exception

    def start(self, fn, *args) -> None:
        def work():
            try:
                self.done.emit(fn(*args), None)
            except Exception as e:  # handed to the caller, which decides what to show
                self.done.emit(None, e)
        threading.Thread(target=work, daemon=True).start()


class ManagedProcess(QObject):
    output = Signal(str)     # one line of stdout/stderr (merged, in order)
    finished = Signal(object)  # exit code (object: Windows status codes don't fit a 32-bit signed int)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._proc: subprocess.Popen | None = None

    @property
    def running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    @property
    def pid(self) -> int | None:
        return self._proc.pid if self._proc else None

    def start(self, argv: list[str], cwd: str, env: dict | None = None) -> None:
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        self._proc = subprocess.Popen(
            argv, cwd=cwd, env=env,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace", bufsize=1, creationflags=flags,
        )
        threading.Thread(target=self._pump, args=(self._proc,), daemon=True).start()

    def _pump(self, proc: subprocess.Popen) -> None:
        assert proc.stdout is not None
        for line in proc.stdout:
            self.output.emit(line.rstrip("\r\n"))
        code = proc.wait()
        if code > 0x7FFFFFFF:  # Windows NTSTATUS, e.g. 0xC0000005 -> show it as the usual negative number
            code -= 1 << 32
        self.finished.emit(code)

    def send_line(self, text: str = "") -> bool:
        """Write one line to the process's standard input (what pressing Enter in its terminal would do)."""
        if not self.running or self._proc.stdin is None:
            return False
        try:
            self._proc.stdin.write(text + "\n")
            self._proc.stdin.flush()
            return True
        except (OSError, ValueError):
            return False

    def kill_tree(self) -> None:
        """Last resort: end the process and everything it started (driver, browser)."""
        if not self.running:
            return
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(self._proc.pid), "/T", "/F"],
                           capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
        else:
            self._proc.kill()

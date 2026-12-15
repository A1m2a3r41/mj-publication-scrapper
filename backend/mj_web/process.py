"""A child process (argument list, never a shell) whose output lines and exit code are delivered to the asyncio
loop by a reader thread, so a long Selenium run never blocks the API. Same behaviour as the desktop app's
mj_ui.process.ManagedProcess, without Qt."""
from __future__ import annotations

import asyncio
import os
import signal
import subprocess
import threading
from typing import Callable

NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
EXIT_GRACE = 3.0  # seconds to read the last output after the process ended


class _ProcessGroup:
    """Everything the child starts (driver, browser), so it can be ended even after the child itself is gone:
    a Windows job object, or a POSIX process group."""

    def __init__(self, proc: subprocess.Popen) -> None:
        self._proc, self._job = proc, None
        if os.name == "nt":
            try:
                import ctypes
                from ctypes import wintypes
                k32 = ctypes.WinDLL("kernel32", use_last_error=True)
                k32.CreateJobObjectW.restype = wintypes.HANDLE
                k32.CreateJobObjectW.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR)
                k32.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
                k32.AssignProcessToJobObject.restype = wintypes.BOOL
                k32.TerminateJobObject.argtypes = (wintypes.HANDLE, wintypes.UINT)
                k32.CloseHandle.argtypes = (wintypes.HANDLE,)
                job = k32.CreateJobObjectW(None, None)
                if job and k32.AssignProcessToJobObject(job, wintypes.HANDLE(int(proc._handle))):
                    self._k32, self._job = k32, job
                elif job:
                    k32.CloseHandle(job)
            except (OSError, AttributeError, ValueError):
                self._job = None

    def kill(self) -> None:
        """End the child and everything it started that is still running."""
        if self._job:
            self._k32.TerminateJobObject(self._job, 1)
        elif os.name == "nt":
            if self._proc.poll() is None:
                subprocess.run(["taskkill", "/PID", str(self._proc.pid), "/T", "/F"], capture_output=True,
                               creationflags=NO_WINDOW)
        else:
            try:
                os.killpg(self._proc.pid, signal.SIGKILL)
            except OSError:
                pass

    def close(self) -> None:
        if self._job:
            self._k32.CloseHandle(self._job)
            self._job = None


class ChildProcess:
    def __init__(self, loop: asyncio.AbstractEventLoop, on_line: Callable[[str], None],
                 on_exit: Callable[[int], None]) -> None:
        self._loop, self._on_line, self._on_exit = loop, on_line, on_exit
        self._proc: subprocess.Popen | None = None
        self._group: _ProcessGroup | None = None
        self._ended = False

    @property
    def running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    @property
    def pid(self) -> int | None:
        return self._proc.pid if self._proc else None

    def start(self, argv: list[str], cwd: str, env: dict) -> None:
        self._proc = subprocess.Popen(
            argv, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace", bufsize=1, creationflags=NO_WINDOW,
            start_new_session=os.name != "nt")
        self._group = _ProcessGroup(self._proc)
        reader = threading.Thread(target=self._read, args=(self._proc,), daemon=True,
                                  name=f"child-out-{self._proc.pid}")
        reader.start()
        threading.Thread(target=self._wait, args=(self._proc, reader), daemon=True,
                         name=f"child-wait-{self._proc.pid}").start()

    def _read(self, proc: subprocess.Popen) -> None:
        assert proc.stdout is not None
        try:
            for line in proc.stdout:
                if self._ended:
                    break
                self._loop.call_soon_threadsafe(self._on_line, line.rstrip("\r\n"))
        except (OSError, ValueError):
            pass

    def _wait(self, proc: subprocess.Popen, reader: threading.Thread) -> None:
        """The exit is reported when the child ends, not when its output closes: a process it started (a browser
        driver) can inherit the output pipe and keep it open for ever. Such leftovers are ended."""
        code = proc.wait()
        reader.join(EXIT_GRACE)
        if reader.is_alive():  # something the child started still holds the output: end it
            self._group.kill()
            reader.join(EXIT_GRACE)
        else:
            self._group.kill()  # nothing should be left; ends an orphaned driver/browser if there is one
        self._ended = True
        self._group.close()
        if code > 0x7FFFFFFF:  # Windows NTSTATUS (e.g. 0xC0000005) as the usual negative number
            code -= 1 << 32
        self._loop.call_soon_threadsafe(self._on_exit, code)

    def send_line(self, text: str = "") -> bool:
        """What pressing Enter in the scraper's terminal does (the scraper skips the window it waits on)."""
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
        if self._group and not self._ended:
            self._group.kill()


def child_env(extra: dict | None = None) -> dict:
    env = os.environ.copy()
    env.update(PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
    env.update(extra or {})
    return env


def pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH", "/FO", "CSV"], capture_output=True,
                             text=True, creationflags=NO_WINDOW).stdout
        return f'"{pid}"' in out
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False

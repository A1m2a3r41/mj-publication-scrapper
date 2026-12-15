"""The dashboard learns that the scraper ended even when a process it started (a browser driver) inherited its
output pipe and is still running; such leftovers are ended."""
import asyncio
import sys
import time

from mj_web.process import ChildProcess, pid_alive

CHILD = r"""
import subprocess, sys
# like Selenium on Windows before the fix: the driver inherits every handle, including our output pipe
g = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"], close_fds=False)
print("grandchild", g.pid, flush=True)
"""


def test_exit_is_reported_and_leftovers_are_ended():
    async def run():
        loop = asyncio.get_running_loop()
        lines, done = [], loop.create_future()
        p = ChildProcess(loop, lines.append, lambda code: done.done() or done.set_result(code))
        t0 = time.monotonic()
        p.start([sys.executable, "-c", CHILD], cwd=".", env=None)
        code = await asyncio.wait_for(done, 30)
        return code, lines, time.monotonic() - t0

    code, lines, took = asyncio.run(run())
    assert code == 0 and took < 15
    pid = int(next(ln for ln in lines if ln.startswith("grandchild")).split()[1])
    for _ in range(20):
        if not pid_alive(pid):
            break
        time.sleep(0.25)
    assert not pid_alive(pid)

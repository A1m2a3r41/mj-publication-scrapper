"""mj_worker.exe (packaged build only).

    mj_worker.exe <bundled script.py> [arguments...]

runs the script the way `python -u script.py [arguments...]` does, through mj_ui/child_runner.py (Stop file,
clean exit). The app starts it with its output piped and no console window; it is a console program so that
those pipes work exactly as they do for python.exe.
"""
import sys

for stream in (sys.stdout, sys.stderr):  # = PYTHONIOENCODING=utf-8 + PYTHONUNBUFFERED=1
    if stream is not None:
        stream.reconfigure(encoding="utf-8", errors="replace", line_buffering=True, write_through=True)

from mj_ui.child_runner import main  # noqa: E402

if __name__ == "__main__":
    main()

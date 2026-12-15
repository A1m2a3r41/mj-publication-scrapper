"""Start the dashboard (API + web page on one port) from the project root:

    python run.py                      # same as: cd backend; python -m mj_web
    python run.py --port 9000
    python run.py users add NAME --admin
"""
import runpy
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "backend"))
runpy.run_module("mj_web", run_name="__main__", alter_sys=True)

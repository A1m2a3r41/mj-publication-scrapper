"""Desktop UI for mj_search_selenium.py (the older PySide6 app; the web dashboard is in ../backend).

    python desktop/app.py

The scraper itself is unchanged and still works from the command line on its own.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))  # mj_ui and the scraper live there

from mj_ui.app import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())

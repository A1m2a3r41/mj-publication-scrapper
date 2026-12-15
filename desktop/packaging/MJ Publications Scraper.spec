# PyInstaller build of the desktop app (run packaging\build.bat).
#
# One folder, two programs sharing the same bundled Python and libraries:
#   MJ Publications Scraper.exe  the app (windowed)
#   mj_worker.exe                runs the bundled mj_search_selenium.py / translate_output.py like `python -u`
#                                (console program so the app can read its output through pipes; the app starts it
#                                without a console window)
# The two scripts are also bundled as plain .py files: the worker runs them with runpy, unchanged.
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

HERE = Path(SPECPATH)
ROOT = HERE.parent
NAME = "MJ Publications Scraper"
ICON = str(HERE / "app.ico")

scripts = [(str(ROOT / "mj_search_selenium.py"), "."), (str(ROOT / "translate_output.py"), ".")]
# Selenium's JS atoms and the Windows selenium-manager.exe (finds or downloads the browser driver); the Linux/macOS
# builds of selenium-manager are left out.
selenium_data = [(src, dst) for src, dst in collect_data_files("selenium")
                 if not any(os_dir in dst.replace("\\", "/") for os_dir in ("/linux", "/macos"))]
# selenium.webdriver imports its browser modules lazily (webdriver.EdgeOptions etc.), invisible to the analysis
hidden = collect_submodules("selenium") + collect_submodules("deep_translator")
excludes = ["tkinter", "playwright", "mj_search", "matplotlib", "numpy", "pandas", "PIL", "IPython", "pytest"]

app_a = Analysis([str(ROOT / "app.py")], pathex=[str(ROOT)], datas=scripts + selenium_data,
                 hiddenimports=["mj_search_selenium"] + hidden, excludes=excludes)
worker_a = Analysis([str(HERE / "worker.py")], pathex=[str(ROOT)], datas=scripts + selenium_data,
                    hiddenimports=["mj_search_selenium", "translate_output"] + hidden,
                    excludes=excludes + ["PySide6", "shiboken6"])

app_exe = EXE(PYZ(app_a.pure), app_a.scripts, [], exclude_binaries=True, name=NAME, icon=ICON,
              console=False, upx=False)
worker_exe = EXE(PYZ(worker_a.pure), worker_a.scripts, [("u", None, "OPTION"), ("X utf8_mode=1", None, "OPTION")],
                 exclude_binaries=True, name="mj_worker", icon=ICON, console=True, upx=False)

COLLECT(app_exe, app_a.binaries, app_a.datas,
        worker_exe, worker_a.binaries, worker_a.datas,
        name=NAME, upx=False)

"""Runs mj_search_selenium.py unchanged, as `python mj_search_selenium.py ...` would, with two additions for the UI:

1. Stop: when the file named by MJ_UI_STOP_FILE appears, a KeyboardInterrupt is raised in the scraper exactly as
   if Ctrl+C had been pressed, so its own `finally` block saves the results, quits the browser and removes the
   temporary profile copy.
2. Clean exit: the scraper's Enter-to-skip thread blocks in input() on stdin. When stdin is a pipe (as here)
   Python 3.11 can crash during interpreter shutdown because of that blocked daemon thread, losing the exit code.
   So once the scraper has finished, output is flushed and the process ends with os._exit(code). By then the
   scraper has already written its files, quit the browser and deleted its temporary profile.

Usage: python -u child_runner.py <path/to/mj_search_selenium.py> [scraper arguments...]
"""
import _thread
import os
import runpy
import sys
import threading
import time
import traceback
from pathlib import Path


def watch_stop_file(path: str) -> None:
    while not os.path.exists(path):
        time.sleep(0.3)
    _thread.interrupt_main()  # -> KeyboardInterrupt in the main thread, like Ctrl+C


def exit_code(e: SystemExit) -> int:
    if e.code is None:
        return 0
    if isinstance(e.code, int):
        return e.code
    print(e.code, file=sys.stderr)
    return 1


def main() -> None:
    script = Path(sys.argv[1]).resolve()
    sys.argv = [str(script)] + sys.argv[2:]
    if getattr(sys, "frozen", False):  # packaged: keep the bundle's own import path, add the script's folder
        if str(script.parent) not in sys.path:
            sys.path.append(str(script.parent))
    else:
        sys.path[0] = str(script.parent)
    stop_file = os.environ.get("MJ_UI_STOP_FILE")
    if stop_file:
        threading.Thread(target=watch_stop_file, args=(stop_file,), daemon=True).start()
    code = 0
    try:
        runpy.run_path(str(script), run_name="__main__")
    except SystemExit as e:  # the scraper ends with sys.exit(main())
        code = exit_code(e)
    except KeyboardInterrupt:
        print("\nStopped by you before the scraper started its search loop.")
        code = 130
    except BaseException:  # same as an uncaught exception in `python script.py`
        traceback.print_exc()
        code = 1
    finally:
        for stream in (sys.stdout, sys.stderr):
            try:
                stream.flush()
            except (OSError, ValueError, AttributeError):
                pass
        os._exit(code)


if __name__ == "__main__":
    main()

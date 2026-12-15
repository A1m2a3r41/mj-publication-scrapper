"""Stand-in for mj_search_selenium.py in tests: no browser, same command line, same console output, same files.

It reuses the real scraper's argument parser, period/window arithmetic, ResultWriter (CSV + JSON), safe_point
(pause) and EnterWatcher (skip), and prints the same lines the real one prints.

FAKE_SCENARIO: one entry per window, comma separated:
    <n>          n result rows (200 = the site's cap -> the WARNING line)
    empty        the site reports no publications
    wait         never "solved": waits for Enter (skip) or Stop
    pagefail:<n> n rows, then the next result page does not load
FAKE_ROW_S / FAKE_CAPTCHA_S: delays.
"""
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, os.environ["MJ_PROJECT_DIR"])
import mj_search_selenium as s  # noqa: E402


def record(d, i, n):
    content = (f"Publica-se que em relação à entidade:\nNº de Matrícula/NIPC: {500000000 + i}\n"
               f"Firma: EMPRESA {i} LDA\nNatureza Jurídica: SOCIEDADE POR QUOTAS\n"
               f"Sede: Rua {i}\nDistrito: {'Lisboa' if i % 2 else 'Porto'}  Concelho: "
               f"{'Sintra' if i % 2 else 'Maia'} Freguesia: Centro\n"
               f"pelo pedido Dep {i}/{d.isoformat()}, foi efectuado o seguinte acto de registo:\n"
               f"DEP {i} - PRESTAÇÃO DE CONTAS INDIVIDUAL")
    return {"nif_nipc": str(500000000 + i), "entity_name": f"EMPRESA {i} LDA", "publication_date": d.isoformat(),
            "registration_number": str(500000000 + i), "company_name": f"EMPRESA {i} LDA",
            "legal_nature": "SOCIEDADE POR QUOTAS", "registered_office": f"Rua {i}", "capital": None,
            "publication_type": "PRESTAÇÃO DE CONTAS INDIVIDUAL" if i % 3 else "CONVOCATÓRIA",
            "publication_content": content}


def main() -> int:
    a = s.parse_args()
    start, end = s.resolve_period(a)
    windows = s.date_windows(start, end, a.window_days)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    scenario = [x for x in os.environ.get("FAKE_SCENARIO", "").split(",") if x] or ["5"]
    row_s, captcha_s = float(os.environ.get("FAKE_ROW_S", "0.01")), float(os.environ.get("FAKE_CAPTCHA_S", "0.05"))
    print(f"Period {s.fmt(start)} -> {s.fmt(end)}: {len(windows)} search window(s) of up to {a.window_days} days.")
    print("Each window needs one captcha solve + Search click by you; the browser stays open until all are done.\n")
    writer = s.ResultWriter(out, start, end, json_only=a.json_only)
    enter = s.EnterWatcher()
    done = 0
    counter = 0
    try:
        for wi, (w_start, w_end) in enumerate(windows, 1):
            spec = scenario[(wi - 1) % len(scenario)]
            s.safe_point()
            print(f"\n=== Window {wi}/{len(windows)}: {s.fmt(w_start)} -> {s.fmt(w_end)} ===")
            print(f"Form pre-filled: {s.fmt(w_start)} -> {s.fmt(w_end)}, type={a.type}")
            print(">>> In the browser: solve the captcha, then press Search yourself.")
            print(">>> (Press Enter here to skip this window.)")
            enter.pressed.clear()
            if spec == "wait":
                while not enter.pressed.is_set():
                    time.sleep(0.05)
                print("  window skipped.")
                done += 1
                continue
            time.sleep(captcha_s)
            if spec == "empty":
                print("  the site reports no publications for this window.")
                done += 1
                continue
            n, fail = (int(spec.split(":")[1]), True) if spec.startswith("pagefail") else (int(spec), False)
            seen, page = 0, 1
            while seen < n:
                rows = min(20, n - seen)
                print(f"  page {page}: {rows} row(s)")
                for i in range(rows):
                    s.safe_point()
                    time.sleep(row_s)
                    counter += 1
                    rec = record(w_start, counter, rows)
                    writer.add(rec)
                    seen += 1
                    print(f"    [{i + 1}/{rows}] {rec['publication_date']}  {rec['nif_nipc']}  "
                          f"{rec['entity_name'][:40]}  (8 detail fields)")
                writer.save_json()
                if fail and seen < n + 1:
                    print(f"  page {page + 1} did not load in 30s; stopping this window here.")
                    break
                page += 1
            print(f"  window done: {seen} row(s); total so far {len(writer.records)}")
            if seen >= s.SITE_RESULT_LIMIT:
                print(f"  WARNING: exactly {seen} results and no further page: the site probably stops at "
                      f"{s.SITE_RESULT_LIMIT} results per search, so this window is likely INCOMPLETE.")
            done += 1
    except KeyboardInterrupt:
        print("\nStopped by you (Ctrl+C).")
    finally:
        writer.finish(False)
    print(f"\n{done}/{len(windows)} window(s) processed, {len(writer.records)} publication(s) saved:"
          + "".join(f"\n  {p}" for p in writer.paths()))
    return 0 if done == len(windows) else 1


if __name__ == "__main__":
    sys.exit(main())

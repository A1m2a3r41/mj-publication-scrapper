"""Read the scraper's output files back and summarise them. Read-only: the files are never changed."""
from __future__ import annotations

import csv
import json
from collections import Counter
from datetime import date, datetime
from pathlib import Path

DETAIL_FIELDS = ("company_name", "legal_nature", "registered_office", "capital", "registration_number")


def parse_json_list(text: str) -> list:
    """A scraper JSON file. One written record by record (--json-only) that is still being written, or was cut
    short by a crash, lacks its closing bracket (and maybe the end of its last record): it is read up to its last
    complete record."""
    try:
        data = json.loads(text)
    except ValueError:
        t = text.rstrip()
        if not t.startswith("["):
            raise
        if t == "[":
            return []
        try:
            data = json.loads(t + "\n]")
        except ValueError:
            end = t.rfind("\n  }")  # the end of the last complete record
            if end < 0:
                return []
            data = json.loads(t[:end + 4] + "\n]")
    if not isinstance(data, list):
        raise ValueError("The JSON file does not hold a list of records.")
    return data


def load_records(path: Path) -> tuple[list[dict], list[str]]:
    """Read a scraper output file as it is (same readers as translate_output.py). Values become strings."""
    if path.suffix.lower() == ".json":
        data = parse_json_list(path.read_text(encoding="utf-8"))
        columns: list[str] = []
        for r in data:
            for k in r:
                if k not in columns:
                    columns.append(k)
        return [{k: ("" if v is None else str(v)) for k, v in r.items()} for r in data], columns
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        rows = [{k: (v or "") for k, v in r.items() if k is not None} for r in reader]
        return rows, list(reader.fieldnames or [])


def parse_date(value: str) -> date | None:
    v = (value or "").strip()[:10]
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y"):
        try:
            return datetime.strptime(v, fmt).date()
        except ValueError:
            pass
    return None


def human_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n} B"


def summarize(csv_path: str, json_path: str, reported: int | None) -> dict:
    """Counts and checks for the finished job's files. `reported` is the record count the scraper printed."""
    out: dict = {"issues": [], "files": []}
    rows: list[dict] | None = None
    counts: dict[str, int] = {}
    for kind, p in (("CSV", csv_path), ("JSON", json_path)):
        if not p:
            continue  # not produced (e.g. the scraper wrote only the JSON)
        path = Path(p)
        if not path.is_file():
            out["issues"].append(f"The {kind} file was not found: {p or '-'}")
            continue
        try:
            recs, _ = load_records(path)
        except (OSError, ValueError, csv.Error) as e:
            out["issues"].append(f"The {kind} file could not be read: {e}")
            continue
        counts[kind] = len(recs)
        out["files"].append({"kind": kind, "path": str(path), "records": len(recs),
                             "size": human_size(path.stat().st_size)})
        if kind == "JSON" or rows is None:
            rows = recs  # JSON is complete and typed; CSV is the fallback

    if len(set(counts.values())) > 1:
        out["issues"].append(f"The CSV has {counts.get('CSV')} records but the JSON has {counts.get('JSON')}.")
    if reported is not None and counts and reported not in counts.values():
        out["issues"].append(f"The scraper reported {reported} records but the files hold "
                             + " / ".join(f"{k} {v}" for k, v in counts.items()) + ".")
    rows = rows or []
    out["records"] = len(rows)
    out["unique_nif"] = len({r.get("nif_nipc", "").strip() for r in rows if r.get("nif_nipc", "").strip()})
    out["with_details"] = sum(any((r.get(f) or "").strip() for f in DETAIL_FIELDS) for r in rows)
    out["with_content"] = sum(bool((r.get("publication_content") or "").strip()) for r in rows)
    dates = [d for d in (parse_date(r.get("publication_date", "")) for r in rows) if d]
    out["date_min"] = min(dates).strftime("%d/%m/%Y") if dates else ""
    out["date_max"] = max(dates).strftime("%d/%m/%Y") if dates else ""
    out["top_types"] = Counter(r.get("publication_type") or "(none)" for r in rows).most_common(5)
    out["ok"] = not out["issues"]
    return out


def summary_lines(s: dict) -> list[str]:
    if not s:
        return []
    lines = [f"{s.get('records', 0):,} records, {s.get('unique_nif', 0):,} distinct NIF/NIPC"
             + (f", published {s['date_min']} → {s['date_max']}" if s.get("date_min") else "")]
    n = s.get("records", 0) or 0
    if n:
        lines.append(f"Full details for {s.get('with_details', 0):,} of {n:,}; publication content for "
                     f"{s.get('with_content', 0):,} of {n:,}")
    for f in s.get("files", []):
        lines.append(f"{f['kind']}: {f['records']:,} records, {f['size']} — {f['path']}")
    if s.get("top_types"):
        lines.append("Top publication types: " + "; ".join(f"{t} ({c})" for t, c in s["top_types"]))
    lines += ["⚠ " + i for i in s.get("issues", [])]
    return lines

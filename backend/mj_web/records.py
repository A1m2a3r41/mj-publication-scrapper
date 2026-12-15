"""Records of a job: read from the database once the job has finished and its records are stored there (with
PostgreSQL), otherwise from the scraper's own CSV/JSON files. A few read-only fields are derived from the
publication text; then the records are searched, filtered, sorted, paginated and exported.

Exact format: every record is kept exactly as the scraper wrote it (its "raw" form: same keys, same order, null
where the scraper wrote null), and exports are written with the scraper's own writers (scraper_csv, scraper_json):
an exported file is byte-for-byte what the scraper would have written for those records.

Unique rows: row_key() fingerprints a record by the scraper's ten columns. The database stores each fingerprint
once, however many jobs found it, and exports never repeat a record.

Derived fields (shown only, never written back to the scraper's files):
  district, municipality, parish   from 'Distrito: X  Concelho: Y Freguesia: Z' in the publication text. The
                                   site's search form can filter by district only, so municipality is a
                                   post-extraction filter.
  publication_reference            the registration request, e.g. 'Dep 509/2026-11-10'
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import unicodedata
from datetime import date
from pathlib import Path

from mj_ui.bridge import FIELDS
from mj_ui.output_check import parse_date, parse_json_list

DERIVED = ("district", "municipality", "parish", "publication_reference")
RE_GEO = re.compile(r"Distrito:\s*(?P<d>.+?)\s+Concelho:\s*(?P<m>.+?)\s+Freguesia:\s*(?P<p>[^\n]+)", re.I)
RE_REF = re.compile(r"pelo pedido\s+(?P<r>[^,\n]+?)\s*,", re.I)
SORTABLE = set(FIELDS) | set(DERIVED)

_cache: dict[tuple, list[dict]] = {}
_MIN_DATE = date.min


def fold(s) -> str:
    s = unicodedata.normalize("NFKD", str(s or ""))
    return "".join(c for c in s if not unicodedata.combining(c)).lower()


def read_raw(path: Path) -> list[dict]:
    """The records of a scraper (or translate_output.py) file exactly as written. A JSON file keeps null vs ""; a
    CSV cannot tell them apart, so its empty cells become null, which is what the scraper writes to its JSON for a
    missing value."""
    if path.suffix.lower() == ".json":  # also one still being written record by record (--json-only)
        return [dict(r) for r in parse_json_list(path.read_text(encoding="utf-8"))]
    with path.open(encoding="utf-8-sig", newline="") as f:
        return [{k: (None if v == "" else v) for k, v in r.items() if k is not None} for r in csv.DictReader(f)]


def _load(path: Path) -> list[dict]:
    """read_raw(), cached until the file changes."""
    st = path.stat()
    key = (str(path), st.st_mtime_ns, st.st_size)
    if key not in _cache:
        if len(_cache) > 16:
            _cache.clear()
        _cache[key] = read_raw(path)
    return _cache[key]


def row_key(raw: dict) -> str:
    """Fingerprint of a record: its ten scraper columns, exactly (null and "" are the same, as in the CSV)."""
    values = ["" if raw.get(f) is None else str(raw.get(f)) for f in FIELDS]
    return hashlib.sha256(json.dumps(values, ensure_ascii=False).encode("utf-8")).hexdigest()


def record_date(raw: dict):
    v = raw.get("publication_date")
    return parse_date(str(v)) if v else None


def display(raw: dict) -> dict:
    """The record as the dashboard shows it: empty values as null, everything else as text."""
    return {k: (None if v in ("", None) else str(v)) for k, v in raw.items()}


def segment_file(seg: dict, lang: str = "pt", running: bool = False) -> Path | None:
    """The file to read for one segment. While the scraper runs, the CSV is the freshest (it is written row by
    row; the JSON only after each result page)."""
    csv_p, json_p = Path(seg.get("csv") or ""), Path(seg.get("json") or "")  # no CSV: Path("") (no name)
    if lang == "en":
        csv_p, json_p = (p.with_name(f"{p.stem}_en{p.suffix}") if p.name else p for p in (csv_p, json_p))
    order = (csv_p, json_p) if running else (json_p, csv_p)
    return next((p for p in order if p.name and p.is_file()), None)


def source_files(job: dict, lang: str = "pt", running: bool = False) -> list[Path]:
    """One file per segment that has one."""
    return [f for seg in job.get("segments") or [] if (f := segment_file(seg, lang, running))]


def in_database(job: dict, store=None) -> bool:
    """True when the job's records have been copied into the database (finished jobs, with PostgreSQL)."""
    return bool(store is not None and getattr(store, "stores_records", False) and job.get("records_db"))


def has_translation(job: dict, store=None) -> bool:
    if in_database(job, store):
        return "en" in (job["records_db"].get("langs") or [])
    return bool(source_files(job, "en"))


def segment_paths(seg: dict, lang: str = "pt") -> list[Path]:
    """Every data file of a segment that exists (CSV and JSON), Portuguese or the English copy."""
    out = []
    for key in ("csv", "json"):
        p = Path(seg.get(key) or "")
        if not p.name:
            continue
        if lang == "en":
            p = p.with_name(f"{p.stem}_en{p.suffix}")
        if p.is_file():
            out.append(p)
    return out


def best_rows(seg: dict, lang: str = "pt") -> list[dict] | None:
    """The complete records of a finished segment: the JSON (exact nulls) unless it is shorter than the CSV
    (a classic run writes the CSV row by row and the JSON per page; with --json-only there is only the JSON,
    itself written record by record)."""
    by_kind = {}
    for p in segment_paths(seg, lang):
        try:
            by_kind[p.suffix.lower()] = read_raw(p)
        except (OSError, ValueError, UnicodeDecodeError):
            pass
    js, cs = by_kind.get(".json"), by_kind.get(".csv")
    if js is not None and (cs is None or len(js) >= len(cs)):
        return js
    return cs


def file_parts(job: dict) -> list[tuple[int, list[dict], list[dict] | None]]:
    """Every record of a finished job, from its files, for the database: [(segment, rows, English rows or None)].
    The English copy is used only if it has the same number of rows (it is a row-by-row translation)."""
    parts = []
    for si, seg in enumerate(job.get("segments") or []):
        rows = best_rows(seg, "pt")
        if rows is None:
            continue
        en = best_rows(seg, "en")
        parts.append((si, rows, en if en is not None and len(en) == len(rows) else None))
    return parts


def data_files(job: dict) -> list[Path]:
    """Every scraper data file of a job (CSV/JSON and their English copies) that still exists."""
    files = [p for seg in job.get("segments") or [] for lang in ("pt", "en") for p in segment_paths(seg, lang)]
    for f in job.get("translated_files") or []:
        p = Path(f)
        if p.is_file() and p not in files:
            files.append(p)
    return files


_db_cache: dict[tuple, dict[int, list[dict]]] = {}


def _db_rows(store, job: dict, lang: str) -> dict[int, list[dict]]:
    key = (job["id"], lang, job["records_db"].get("imported_at"))
    if key not in _db_cache:
        if len(_db_cache) > 16:
            _db_cache.clear()
        _db_cache[key] = store.load_records(job["id"], lang)
    return _db_cache[key]


def _db_first_jobs(store, job: dict) -> dict[int, list]:
    key = (job["id"], "first", job["records_db"].get("imported_at"))
    if key not in _db_cache:
        if len(_db_cache) > 16:
            _db_cache.clear()
        _db_cache[key] = store.job_first_jobs(job["id"])
    return _db_cache[key]


def derive(rec: dict) -> dict:
    text = rec.get("publication_content") or ""
    out = {k: None for k in DERIVED}
    if m := RE_GEO.search(text):
        out.update(district=m["d"].strip(), municipality=m["m"].strip(), parish=m["p"].strip())
    if m := RE_REF.search(text):
        out["publication_reference"] = m["r"].strip()
    return out


def load_job_records(jobs: list[dict], lang: str = "pt", running_ids: frozenset = frozenset(),
                     store=None) -> list[dict]:
    """Records of one or more jobs (a job plus its retries), in scraping order, each with derived fields, a stable
    row number, a duplicate marker and its exact form (_raw). Derived fields always come from the Portuguese text.
    Finished jobs whose records are in the database are read from there; others from the scraper's files.

    A record that repeats an earlier one exactly (all ten scraper columns, e.g. a retried window overlapping the
    original) is marked with _duplicate_of; the database and every export keep it once. A record whose
    publication an earlier job had already stored in the database is marked with _stored_by (that job's id)."""
    out: list[dict] = []
    seen: dict[str, int] = {}
    for job in jobs:
        running = job["id"] in running_ids
        firsts: dict[int, list] = {}
        if not running and in_database(job, store):
            firsts = _db_first_jobs(store, job)
            pt_db = _db_rows(store, job, "pt")
            en_db = _db_rows(store, job, "en") if lang == "en" else {}
            pt_parts = [pt_db[k] for k in sorted(pt_db)]
            en_parts = [en_db.get(k) or [] for k in sorted(pt_db)] if lang == "en" else []
        else:
            pt_parts = [_load(f) for f in source_files(job, "pt", running)]
            en_parts = [_load(f) for f in source_files(job, "en", running)] if lang == "en" else []
        seg_keys = sorted(firsts)
        for i, pt in enumerate(pt_parts):
            first_of = firsts.get(seg_keys[i], []) if i < len(seg_keys) else []
            shown = pt
            if lang == "en" and i < len(en_parts) and len(en_parts[i]) == len(pt) and None not in en_parts[i]:
                shown = en_parts[i]
            for j, raw in enumerate(shown):
                r = display(raw)
                r["_raw"] = raw  # exact form, for exports (removed from API answers)
                r.update(derive(display(pt[j])))
                r["_row"] = len(out) + 1
                r["_job"] = job["id"]
                first = first_of[j] if j < len(first_of) else None
                r["_stored_by"] = first if first and first != job["id"] else None
                key = row_key(pt[j])
                r["_duplicate_of"] = seen.get(key)
                seen.setdefault(key, r["_row"])
                out.append(r)
    return out


_all_cache: dict[tuple, list[dict]] = {}


def load_all_records(store, jobs: list[dict], lang: str = "pt", final: frozenset = frozenset()) -> list[dict]:
    """Every stored record once, as load_job_records shows them, oldest publication first; _job is the job that
    first found it. With PostgreSQL: the database. Without: the files of finished jobs (statuses in `final`),
    a record keeping its first appearance."""
    if getattr(store, "stores_records", False):
        key = ("db", lang, store.records_version())
        if key not in _all_cache:
            rows = store.publications()
            _all_cache.clear()
            _all_cache[key] = [_shown(pt, en if lang == "en" else None, first, i)
                               for i, (pt, en, first) in enumerate(rows)]
        return _all_cache[key]
    done = [j for j in reversed(jobs) if j.get("status") in final]  # oldest first
    key = ("files", lang, tuple((j["id"], j.get("records"), j.get("ended_at"), j.get("records_cleared_at"))
                                for j in done))
    if key not in _all_cache:
        seen: set[str] = set()
        found: list[tuple] = []
        for job in done:
            for seg in job.get("segments") or []:
                pt = best_rows(seg, "pt") or []
                en = best_rows(seg, "en") if lang == "en" else None
                for i, raw in enumerate(pt):
                    k = row_key(raw)
                    if k not in seen:
                        seen.add(k)
                        found.append((raw, en[i] if en and len(en) == len(pt) else None, job["id"]))
        found.sort(key=lambda t: (record_date(t[0]) is None, record_date(t[0]) or _MIN_DATE))
        _all_cache.clear()
        _all_cache[key] = [_shown(pt, en, first, i) for i, (pt, en, first) in enumerate(found)]
    return _all_cache[key]


def _shown(pt: dict, en: dict | None, first_job: str | None, i: int) -> dict:
    raw = en if en is not None else pt
    r = display(raw)
    r["_raw"] = raw
    r.update(derive(display(pt)))
    r.update(_row=i + 1, _job=first_job, _duplicate_of=None, _stored_by=None)
    return r


def clear_caches() -> None:
    _cache.clear()
    _db_cache.clear()
    _all_cache.clear()


def query(records: list[dict], q: str = "", pub_type: str = "", date_from: str = "", date_to: str = "",
          district: str = "", municipality: str = "", hide_duplicates: bool = True) -> list[dict]:
    terms = [fold(t) for t in (q or "").split() if t.strip()]
    res = []
    for r in records:
        if hide_duplicates and r.get("_duplicate_of"):
            continue
        if pub_type and r.get("publication_type") != pub_type:
            continue
        d = (r.get("publication_date") or "")[:10]
        if date_from and (not d or d < date_from):
            continue
        if date_to and (not d or d > date_to):
            continue
        if district and fold(r.get("district")) != fold(district):
            continue
        if municipality and fold(r.get("municipality")) != fold(municipality):
            continue
        if terms:
            hay = fold(" ".join(str(v) for k, v in r.items() if not k.startswith("_") and v))
            if not all(t in hay for t in terms):
                continue
        res.append(r)
    return res


def sort(records: list[dict], field: str = "publication_date", order: str = "desc") -> list[dict]:
    if field not in SORTABLE:
        field = "publication_date"
    present = [r for r in records if r.get(field) not in (None, "")]
    missing = [r for r in records if r.get(field) in (None, "")]
    present.sort(key=lambda r: (fold(r.get(field)), r["_row"]), reverse=(order == "desc"))
    return present + missing  # empty values always last


def facets(records: list[dict]) -> dict:
    def count(field):
        c: dict[str, int] = {}
        for r in records:
            if r.get(field):
                c[r[field]] = c.get(r[field], 0) + 1
        return [{"value": k, "count": v} for k, v in sorted(c.items(), key=lambda kv: (-kv[1], fold(kv[0])))]
    dates = sorted((r.get("publication_date") or "")[:10] for r in records if r.get("publication_date"))
    return {"publication_type": count("publication_type"), "district": count("district"),
            "municipality": count("municipality"), "legal_nature": count("legal_nature"),
            "date_min": dates[0] if dates else None, "date_max": dates[-1] if dates else None,
            "duplicates": sum(1 for r in records if r.get("_duplicate_of"))}


def columns(records: list[dict]) -> list[str]:
    """The scraper's columns (plus any *_en columns the file has), in the scraper's order."""
    extra = []
    for r in records[:50]:
        for k in r:
            if k not in FIELDS and k not in DERIVED and not k.startswith("_") and k not in extra:
                extra.append(k)
    return list(FIELDS) + extra


def raw_columns(rows: list[dict]) -> list[str]:
    """CSV columns as the scraper and translate_output.py write them: the scraper's ten, then any others in the
    order first seen."""
    cols = list(FIELDS)
    for r in rows:
        for k in r:
            if k not in cols:
                cols.append(k)
    return cols


def scraper_csv(rows: list[dict]) -> bytes:
    """Byte-for-byte the scraper's CSV: UTF-8 with BOM (for Excel), Excel dialect (CRLF, minimal quoting), the
    scraper's columns, null written as an empty cell."""
    fields = raw_columns(rows)
    buf = io.StringIO(newline="")
    w = csv.DictWriter(buf, fieldnames=fields, extrasaction="ignore")
    w.writeheader()
    w.writerows({k: ("" if r.get(k) is None else r[k]) for k in fields} for r in rows)
    return buf.getvalue().encode("utf-8-sig")


def scraper_json(rows: list[dict]) -> bytes:
    """Byte-for-byte the scraper's JSON: a list, UTF-8 without BOM, accents unescaped, two-space indent, and the
    line endings of this system (the scraper writes it with Path.write_text, which turns \\n into CRLF on
    Windows; line breaks inside values are escaped, so only the layout changes)."""
    return json.dumps(rows, ensure_ascii=False, indent=2).replace("\n", os.linesep).encode("utf-8")


def export_raw(rows: list[dict], fmt: str) -> bytes:
    return scraper_json(rows) if fmt == "json" else scraper_csv(rows)


def unique(rows: list[dict]) -> list[dict]:
    """Drop repeats of a record (same ten scraper columns), keeping the first."""
    seen: set[str] = set()
    out = []
    for r in rows:
        k = row_key(r)
        if k not in seen:
            seen.add(k)
            out.append(r)
    return out


def export_bytes(records: list[dict], fmt: str) -> bytes:
    """Records from load_job_records (filtered/sorted) in the scraper's exact format, each record once."""
    return export_raw(unique([r.get("_raw") or {k: v for k, v in r.items() if not k.startswith("_")
                                                  and k not in DERIVED} for r in records]), fmt)


def strip_internal(record: dict) -> dict:
    return {k: v for k, v in record.items() if k != "_raw"}

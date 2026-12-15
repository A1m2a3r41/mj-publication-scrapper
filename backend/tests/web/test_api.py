import csv
import io
import json
import zipfile

import pytest
from pathlib import Path

from conftest import H, wait_final, wait_for

CUSTOM = {"period": "custom", "date_from": "2026-11-01", "date_to": "2026-11-25", "pub_type": "commercial"}


def start(client, **body):
    r = client.post("/api/scraping/jobs", json={**CUSTOM, **body}, headers=H)
    assert r.status_code == 201, r.text
    return r.json()


def test_meta_and_preview(client):
    meta = client.get("/api/meta").json()
    assert {c["value"] for c in meta["categories"]} >= {"all", "commercial", "associations"}
    assert "Lisboa" in meta["districts"] and meta["geography"]["municipality"] == "post-extraction"
    p = client.post("/api/scraping/preview", json={"period": "30d"}, headers=H).json()
    assert p["total_days"] == 30 and len(p["windows"]) == 3 and not p["errors"]
    p = client.post("/api/scraping/preview", json={"period": "7d"}, headers=H).json()
    assert p["total_days"] == 7 and len(p["windows"]) == 1
    p = client.post("/api/scraping/preview", json=CUSTOM, headers=H).json()
    assert len(p["windows"]) == 3 and p["estimate"]["captcha_solves"] == 3
    bad = client.post("/api/scraping/preview", json={**CUSTOM, "date_from": "2026-11-30"}, headers=H).json()
    assert any("after" in e for e in bad["errors"])


def test_security(client):
    assert client.post("/api/scraping/preview", json=CUSTOM).status_code == 403  # no X-MJ-Dashboard header
    assert client.get("/api/meta", headers={"host": "evil.example"}).status_code == 400


def test_full_job_completes(client, scenario):
    scenario("12,7,empty")
    job = start(client, client_request_id="req-1")
    again = client.post("/api/scraping/jobs", json={**CUSTOM, "client_request_id": "req-1"}, headers=H)
    assert again.status_code == 201 and again.json()["id"] == job["id"]  # resent request: no 2nd job
    job = wait_final(client, job["id"])
    assert job["status"] == "completed", job
    assert [w["status"] for w in job["windows"]] == ["completed", "completed", "empty"]
    assert job["records"] == 19 and job["window_counts"]["complete"] == 3 and job["percent"] == 100
    assert job["summary"]["ok"] and job["summary"]["records"] == 19
    out = Path(job["out_dir"])
    assert out.name == job["id"] and Path(job["segments"][0]["json"]).name == "publications_20261101_20261125.json"
    assert job["windows"][0]["captcha_seconds"] is not None


def test_one_job_at_a_time_and_pause_resume(client, scenario):
    scenario("40,40", row_s=0.05)
    job = start(client)
    assert client.post("/api/scraping/jobs", json=CUSTOM, headers=H).status_code == 409
    wait_for(client, job["id"], lambda j: j["records"] >= 3)
    client.post(f"/api/scraping/jobs/{job['id']}/pause", headers=H).raise_for_status()
    paused = wait_for(client, job["id"], lambda j: j["status"] == "paused")
    n = paused["records"]
    import time
    time.sleep(0.6)
    assert client.get(f"/api/scraping/jobs/{job['id']}").json()["records"] == n  # nothing happens while paused
    client.post(f"/api/scraping/jobs/{job['id']}/resume", headers=H).raise_for_status()
    job = wait_final(client, job["id"])
    assert job["status"] == "completed" and job["records"] == 120  # 3 windows x 40


def test_stop_keeps_data(client, scenario):
    scenario("30,30,30", row_s=0.05)
    job = start(client)
    wait_for(client, job["id"], lambda j: j["records"] >= 35)  # inside the 2nd window
    client.post(f"/api/scraping/jobs/{job['id']}/stop", headers=H).raise_for_status()
    job = wait_final(client, job["id"])
    assert job["status"] == "interrupted"
    statuses = [w["status"] for w in job["windows"]]
    assert statuses[0] == "completed" and "interrupted" in statuses and statuses[-1] == "not_run"
    base = f"/api/scraping/jobs/{job['id']}"
    rows = list(csv.DictReader(io.StringIO(client.get(f"{base}/download", params={"format": "csv"}).content
                                           .decode("utf-8-sig"))))
    data = client.get(f"{base}/download", params={"format": "json"}).json()
    assert len(rows) == len(data) == job["records"] >= 35  # everything extracted before the stop was kept


def test_capped_window_is_complete_with_a_note_and_skipped_is_not(client, scenario):
    scenario("200,wait,pagefail:30", row_s=0.0)
    job = start(client)
    wait_for(client, job["id"], lambda j: j["waiting_captcha"] and j["current_window"] == 1)
    client.post(f"/api/scraping/jobs/{job['id']}/skip-window", headers=H).raise_for_status()
    job = wait_final(client, job["id"])
    assert job["status"] == "incomplete"  # skipped / stopped-early windows are never presented as complete
    assert [w["status"] for w in job["windows"]] == ["capped", "skipped", "partial"]
    assert job["window_counts"]["complete"] == 1 and job["window_counts"]["capped"] == 1   # the capped one counts
    assert any("most the site shows" in w for w in job["warnings"])

    scenario("3")
    r = client.post(f"/api/scraping/jobs/{job['id']}/retry", json={"mode": "incomplete"}, headers=H)
    assert r.status_code == 201, r.text
    retry = r.json()
    assert retry["parent_id"] == job["id"]
    # only the skipped and stopped-early windows are redone, as they were (contiguous: one segment)
    assert [(s["date_from"], s["date_to"], s["window_days"]) for s in retry["segments"]] == [
        ("2026-11-11", "2026-11-25", 10)]
    assert wait_final(client, retry["id"])["status"] == "completed"


def test_job_with_only_capped_windows_is_completed_and_can_be_searched_by_day(client, scenario):
    scenario("200,5,empty", row_s=0.0)
    job = wait_final(client, start(client)["id"])
    assert job["status"] == "completed", job
    assert job["window_counts"] == {"total": 3, "complete": 3, "finished": 3, "incomplete": 0, "capped": 1}
    assert job["windows"][0]["status"] == "capped" and "limit" in job["windows"][0]["note"]
    assert any("most the site shows" in w for w in job["warnings"])      # the note
    assert client.post(f"/api/scraping/jobs/{job['id']}/retry", json={"mode": "incomplete"},
                       headers=H).status_code == 409                       # nothing incomplete
    scenario("3")
    r = client.post(f"/api/scraping/jobs/{job['id']}/retry", json={"mode": "capped"}, headers=H)
    assert r.status_code == 201, r.text
    assert [(s["date_from"], s["date_to"], s["window_days"]) for s in r.json()["segments"]] == [
        ("2026-11-01", "2026-11-10", 1)]
    wait_final(client, r.json()["id"])


def test_records_filters_export_and_download(client, scenario):
    scenario("30,empty,empty")
    job = wait_final(client, start(client)["id"])
    base = f"/api/scraping/jobs/{job['id']}"
    r = client.get(f"{base}/records", params={"page_size": 10}).json()
    assert r["total"] == 30 and len(r["items"]) == 10
    assert {"municipality", "district", "publication_reference"} <= set(r["items"][0])
    assert {m["value"] for m in r["facets"]["municipality"]} == {"Sintra", "Maia"}
    r = client.get(f"{base}/records", params={"municipality": "sintra", "q": "empresa"}).json()
    assert r["total"] == 15 and all(i["municipality"] == "Sintra" for i in r["items"])
    r = client.get(f"{base}/records", params={"sort": "nif_nipc", "order": "asc"}).json()
    nifs = [i["nif_nipc"] for i in r["items"]]
    assert nifs == sorted(nifs)
    exp = client.get(f"{base}/records/export", params={"format": "csv", "pub_type": "CONVOCATÓRIA"})
    rows = list(csv.DictReader(io.StringIO(exp.content.decode("utf-8-sig"))))
    assert len(rows) == 10 and rows[0]["publication_type"] == "CONVOCATÓRIA"
    assert "municipality" not in rows[0]  # exports keep the scraper's own columns
    z = zipfile.ZipFile(io.BytesIO(client.get(f"{base}/download", params={"format": "zip"}).content))
    assert {n.rsplit(".", 1)[-1] for n in z.namelist()} == {"csv", "json", "log"}
    assert client.get(f"{base}/download", params={"format": "json"}).json()[0]["nif_nipc"]


def test_websocket_streams_progress(client, scenario):
    scenario("25", row_s=0.03)
    job = start(client)
    seen_records, got_log = set(), False
    with client.websocket_connect(f"/ws/scraping/jobs/{job['id']}") as ws:
        while True:
            msg = ws.receive_json()
            if msg["type"] == "log" and msg["lines"]:
                got_log = True
            if msg["type"] == "job":
                seen_records.add(msg["job"]["records"])
                if msg["job"]["status"] in ("completed", "incomplete", "interrupted", "failed"):
                    break
    assert got_log and len(seen_records) >= 3 and max(seen_records) == 75  # 3 windows x 25


def test_failed_launch_is_reported(client, scenario):
    r = client.post("/api/scraping/jobs", json={**CUSTOM, "profile": "no-such-profile-xyz"}, headers=H)
    assert r.status_code == 422 and any("profile" in e.lower() for e in r.json()["errors"])


def test_full_log_download_and_terminal_echo(client, scenario, capsys):
    from mj_web.terminal import terminal
    terminal.start()
    try:
        scenario("4")
        job = wait_final(client, start(client)["id"])
        shown = client.get(f"/api/scraping/jobs/{job['id']}/logs").json()["lines"]  # first: the log only grows
        r = client.get(f"/api/scraping/jobs/{job['id']}/logs/download")
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/plain")
        assert f'job_{job["id"]}.log' in r.headers["content-disposition"]
        text = r.text
        assert "[dashboard] Starting the scraper" in text and "[dashboard] Job completed" in text
        assert len(text.splitlines()) >= len(shown)
        import time
        time.sleep(0.3)  # the terminal thread prints asynchronously
        out = capsys.readouterr().out
        assert f"[{job['id']}] [dashboard] Job completed" in out
    finally:
        terminal.enabled = False


def test_exports_are_exact_and_unique(client, scenario):
    from mj_web import api
    from mj_web import records as rec
    if api.manager.store.kind == "postgres":
        pytest.skip("files are removed once stored: covered by test_auth.test_records_are_stored_in_the_database")
    scenario("6,empty,4")
    job = wait_final(client, start(client)["id"])
    seg = job["segments"][0]
    orig_csv, orig_json = Path(seg["csv"]).read_bytes(), Path(seg["json"]).read_bytes()
    base = f"/api/scraping/jobs/{job['id']}"
    r = client.get(f"{base}/download", params={"format": "csv"})
    assert r.content == orig_csv  # byte for byte what the scraper wrote (BOM, CRLF, nulls as empty cells)
    assert Path(seg["csv"]).name in r.headers["content-disposition"]
    assert client.get(f"{base}/download", params={"format": "json"}).content == orig_json
    assert '"capital": null' in orig_json.decode("utf-8")
    z = zipfile.ZipFile(io.BytesIO(client.get(f"{base}/download", params={"format": "zip"}).content))
    assert z.read(Path(seg["csv"]).name) == orig_csv and z.read(Path(seg["json"]).name) == orig_json
    # the filtered export: same format (header, BOM, CRLF), only the order follows the sort
    exp = client.get(f"{base}/records/export", params={"format": "csv"}).content
    assert exp.startswith(b"\xef\xbb\xbf") and exp.split(b"\r\n")[0] == orig_csv.split(b"\r\n")[0]
    assert sorted(exp.split(b"\r\n")[1:]) == sorted(orig_csv.split(b"\r\n")[1:])

    # the same period again: every record repeats, but no export ever repeats a record
    again = wait_final(client, start(client)["id"])
    assert client.get(f"/api/scraping/jobs/{again['id']}/download", params={"format": "csv"}).content == orig_csv
    for fmt in ("csv", "json"):
        data = client.get("/api/records/export", params={"format": fmt}).content
        rows = (json.loads(data) if fmt == "json"
                else [{k: (v or None) for k, v in r.items()} for r in csv.DictReader(io.StringIO(data.decode("utf-8-sig")))])
        keys = [rec.row_key(r) for r in rows]
        assert len(keys) == len(set(keys)) and set(rec.row_key(r) for r in json.loads(orig_json)) <= set(keys)
    summary = client.get("/api/records/summary").json()
    assert summary["total"] == len(keys) and summary["source"] == "files"
    one_day = client.get("/api/records/export", params={"format": "json", "date_from": "2026-11-01",
                                                         "date_to": "2026-11-01"}).json()
    assert one_day and all(r["publication_date"] == "2026-11-01" for r in one_day)


def test_json_only_writer_is_exact_and_survives_a_crash(tmp_path):
    """--json-only: the JSON written record by record is the same file as before, and one cut short is readable."""
    from datetime import date

    import mj_search_selenium as m
    from mj_ui.output_check import parse_json_list
    recs = [{"nif_nipc": "1", "entity_name": 'AÇÃO, "LDA"', "publication_date": "2026-12-01", "capital": None,
             "publication_content": "linha 1\nlinha 2"}, {f: None for f in m.FIELDS}]
    for n in range(3):
        a, b = tmp_path / f"a{n}", tmp_path / f"b{n}"
        a.mkdir()
        b.mkdir()
        classic, json_only = m.ResultWriter(a, date(2026, 12, 1), date(2026, 12, 1)), \
            m.ResultWriter(b, date(2026, 12, 1), date(2026, 12, 1), json_only=True)
        for r in recs[:n]:
            classic.add(dict(r))
            json_only.add(dict(r))
        classic.finish(False)
        json_only.finish(False)
        assert json_only.json_path.read_bytes() == classic.json_path.read_bytes()
        assert json_only.csv_path is None and not list(b.glob("*.csv"))
    cut = m.ResultWriter(tmp_path, date(2026, 12, 2), date(2026, 12, 2), json_only=True)
    cut.add(dict(recs[0]))
    cut.add(dict(recs[1]))
    text = cut.json_path.read_text(encoding="utf-8")  # no closing bracket: the run "crashed" here
    assert parse_json_list(text) == recs[:1] + [recs[1]]
    assert parse_json_list(text[:-20]) == recs[:1]  # the last record half written: read up to the one before
    assert parse_json_list("[") == []


def test_log_stream_has_no_duplicates_and_holds_the_whole_log(client, scenario):
    """Rebuild the log as the page does (first message, then numbered batches) while the job runs: it must equal
    the log file exactly, with no line twice; afterwards the first message holds the whole log."""
    scenario("40", row_s=0.02)
    job = start(client)
    shown: list[str] = []
    next_line = None
    with client.websocket_connect(f"/ws/scraping/jobs/{job['id']}") as ws:
        while True:
            msg = ws.receive_json()
            if msg["type"] == "log":
                if msg.get("replace"):
                    shown, next_line = list(msg["lines"]), msg["from"] + len(msg["lines"])
                elif msg.get("from") is not None:
                    skip = next_line - msg["from"]
                    shown += msg["lines"][max(skip, 0):]
                    next_line = msg["from"] + len(msg["lines"])
                else:
                    shown += msg["lines"]
            if msg["type"] == "job" and msg["job"]["status"] in ("completed", "incomplete", "interrupted", "failed"):
                break
    job = wait_final(client, job["id"])
    log = Path(job["log_path"]).read_text(encoding="utf-8").splitlines()
    assert shown == log[:len(shown)] and len(shown) >= len(log) - 3   # only end-of-job notes may come later
    assert sum(1 for ln in shown if ln.startswith("[dashboard] Starting the scraper")) == 1
    with client.websocket_connect(f"/ws/scraping/jobs/{job['id']}") as ws:
        ws.receive_json()
        first = ws.receive_json()
    assert first["type"] == "log" and first["from"] == 0 and first["lines"] == log
    r = client.get(f"/api/scraping/jobs/{job['id']}/logs", params={"tail": 5}).json()
    assert r["lines"] == log[-5:] and r["from"] == len(log) - 5

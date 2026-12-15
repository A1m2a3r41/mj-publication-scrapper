# Web dashboard

A browser-based dashboard for creating, monitoring and reviewing scraping jobs on publicacoes.mj.pt. It
drives the existing scraper (`mj_search_selenium.py`) unchanged in behaviour; the command line keeps working
on its own.

The reCAPTCHA is always solved by a person. The dashboard never solves, bypasses or manipulates it: it opens
the browser with the search form pre-filled, tells you when your input is needed, and continues once you have
ticked the box and pressed Search.

## Running it

```powershell
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python run.py users add NAME --admin   # once: the first account (asks for a password)
.venv\Scripts\python run.py            # http://127.0.0.1:8765, opens your browser
.venv\Scripts\python run.py --port 9000 --no-browser
```

While it runs, the terminal shows every job's console output as it happens (each line with the time and the
job id) and sign-ins, failed sign-ins and sign-outs. Add `--no-terminal-logs` to keep the terminal quiet. The
same output is in each job's log file and on the job's page (Logs: **Copy** copies the complete log,
**Download** saves it as a `.log` file).

### Sign-in and accounts

Everyone signs in with a user name and password; nothing but the sign-in page loads without it:

- Pages: opening any dashboard address (`/`, `/records`, `/jobs/<id>`, ...) while signed out redirects to
  `/login?next=<that address>` (done by the server, and again by the front end if a session ends while a page
  is open); after signing in you land on the page you asked for. `next` only ever leads to a page of this site.
- Data: every `/api` route, the API docs and the WebSockets check the session (401 / close code 4401).

```powershell
.venv\Scripts\python run.py users add NAME [--admin]   # create (asks for the password twice)
.venv\Scripts\python run.py users passwd NAME          # new password; signs that user out everywhere
.venv\Scripts\python run.py users list
.venv\Scripts\python run.py users remove NAME
```

The first account is always an admin. Admins can also add, reset, promote and remove accounts on the
**Settings** page; every user can change their own password there. Users and admins can both run and review
jobs and change the scraping settings; only admins manage accounts. There must always be one admin.

- Passwords: at least 8 characters, stored as salted scrypt hashes.
- Tokens: signing in creates a session with two random tokens, each in an `HttpOnly`, `SameSite=Strict`
  cookie (`Secure` over HTTPS). Only their SHA-256 hashes are stored.
  - **Access token** (`mj_access`), **10 minutes** (`MJ_ACCESS_MINUTES`): sent with every request and WebSocket.
  - **Refresh token** (`mj_refresh`), **30 minutes** (`MJ_REFRESH_MINUTES`): sent only to `/api/auth/*`.
    `POST /api/auth/refresh` exchanges it for a new access *and* refresh token; each refresh token works once.
    If a replaced refresh token is sent again (after a 30-second grace for two tabs renewing together), it
    was copied: the whole session is ended.
  - **Session check**: the page calls `GET /api/auth/session` every minute (and when its tab comes back into
    view). It renews the tokens when the access token has under 2½ minutes left, and returns to the sign-in
    page when the session is gone. A request refused because the access token just expired is renewed and
    sent again once.
  - So a sign-in stays valid while the dashboard is open, ends 30 minutes after the dashboard was closed,
    and never lasts more than 12 hours (`MJ_SESSION_HOURS`). It also ends on sign-out, when the password is
    changed or reset (other browsers), or when the account is removed (noticed within a minute).
  - Open WebSockets belong to the session, not to one access token: they stay open across renewals and close
    (code 4401) when the session ends.
- After 5 wrong passwords for a user name within 15 minutes (or 20 from one address), sign-in is refused for
  15 minutes.

### Database (PostgreSQL)

Set `DATABASE_URL` in `backend/.env` (see `.env.example`) or in the environment:

```
DATABASE_URL=postgresql://USER:PASSWORD@HOST:5432/DATABASE
```

If the database does not exist, the dashboard creates it, which needs the `CREATEDB` right
(`ALTER ROLE leadai CREATEDB;`); otherwise an admin creates it (`CREATE DATABASE "MJ-Scrapper-Database" OWNER
leadai;`). The user must be allowed to create tables in it. On first start the dashboard creates its tables and
imports the job history, settings and accounts kept so far in `backend/ui_data/web/` (those files stay as a backup).
Check the connection with `python run.py db check`. If the database cannot be reached the dashboard does
not start, rather than silently writing to local files. Without `DATABASE_URL`, everything stays in local
files as before.

| Table | Holds |
|---|---|
| `mj_settings` | The Settings page (browser, profile, site language, output format, translation) |
| `mj_jobs` | Every job, as JSONB (plus id, parent, status and creation time as columns) |
| `mj_publications` | Every scraped publication **once** (unique on a fingerprint of the scraper's ten columns), stored exactly as the scraper wrote it (`json`: key order and nulls kept), its English copy if one was made, and date/NIF/entity/type columns for searching |
| `mj_job_records` | Which publications each job found, in order (job, segment, row → publication) |
| `mj_users`, `mj_sessions` | Accounts and signed-in sessions |
| `mj_meta` | Schema version, one-time import marker |

**The scraper's output file is temporary, and JSON only.** With a database, the dashboard runs the scraper with
`--json-only`: it writes a single JSON file, record by record (each record is flushed as soon as it is scraped,
so a stopped or crashed job keeps what it collected; a file cut off mid-write is repaired when read). No CSV is
written during the run; CSV is produced from the database when you export. When the job ends, its records (and English copy) are stored
in the database in one transaction; once the database is confirmed to hold every row, the files are deleted
(the job folder too, unless debug pages are left in it). If storing fails, the files stay and storing is retried
at the next start. Jobs from before the database was set up are stored, and their files removed, at startup.

**Unique rows.** A record repeated exactly (all ten scraper columns), for example by a retry or a job over an
overlapping period, is stored once and exported once; the job still lists it among what it found. The job log
says how many records were new and how many were already stored.

**Exports in the scraper's exact format.** Records are kept exactly as scraped and written back with the
scraper's own format: CSV in UTF-8 with BOM, Excel dialect (CRLF, minimal quoting), the scraper's columns, null
as an empty cell; JSON as a two-space-indented list with accents unescaped and this system's line endings. A
job's download is byte-for-byte the file the scraper would have written (minus repeated rows), under the same
name (`publications_<from>_<to>.csv` / `.json`). Exports:

- Job page → Download: CSV, JSON, ZIP (CSV + JSON + English copy + log), English copy.
- **Export** page (sidebar):
  - *Your selection*: what Extracted Records shows (all records or one job, with its filters and sort),
    reached with **Export these records…** on that page.
  - *All stored records*: every unique record, optionally for a publication-date range, in Portuguese or the
    English copy (`GET /api/records/export?format=csv|json&lang=pt|en&date_from&date_to`).
  - *One job*: a job's own files (CSV, JSON, ZIP, English copy), as on its page.
  - *Clear all extracted data* (admins): deletes every stored publication and any scraper files still on disk,
    after the admin enters their own user name and password (wrong attempts count towards the sign-in
    throttle). Refused while a job runs. Jobs stay in the history with their logs, marked as cleared, and are
    never imported again.

**Extracted Records** shows *All stored records* (each publication once, with the job that first found it) or
one job. Search, filters, sorting and pages are applied by the server, which sends only the page shown (25,
50 or 100 rows; up to 5 page numbers at a time, plus first/previous/next/last). A note at the top says what
is already stored: how many unique publications, their publication dates, from how many jobs, and when the
last were added. In a job's list, a publication that an earlier job had already stored is marked
**Stored earlier** (it is stored and exported once), and the job's counts of new and already-stored records
are shown.

Removing a job from the history keeps its records in the database (they stay in Export all records) unless
"Also delete its records" is ticked; records that another job also found are always kept. Job state is written by a background
thread, so a slow or briefly unreachable database never freezes the dashboard; failed writes are retried.

The built front end is served from `backend/mj_web/static/`. To change the front end:

```powershell
cd frontend
npm install
npm run dev      # http://localhost:5173, proxies /api and /ws to the server on 8765
npm run build    # type-checks and writes mj_web/static/
```

Tests (use a stand-in scraper, no browser, no network):

```powershell
.venv\Scripts\pip install pytest httpx
.venv\Scripts\python -m pytest backend/tests/web
```

The tests never use the database in `.env`: they use local files in a temporary folder. To also test the
PostgreSQL store, point `MJ_TEST_DATABASE_URL` at a database; the tests create a throw-away schema
(`mj_test_...`) there and drop it at the end.

## Where files go

| What | Where | Override |
|---|---|---|
| One folder per job: `publications_<from>_<to>.csv/.json` (+ `_en` copies) | `backend/output/jobs/<job id>/` | `MJ_WEB_OUTPUT` |
| Jobs, settings, records, accounts | PostgreSQL when `DATABASE_URL` is set (see above) | `DATABASE_URL`, `MJ_DB_SCHEMA` |
| Without a database: job list, settings, accounts (`users.json`) | `backend/ui_data/web/` | `MJ_WEB_DATA` |
| Logs, run files (stop/pause/lock) | `backend/ui_data/web/` | `MJ_WEB_DATA` |

With a database, only the JSON is written, record by record (`--json-only`). Without one, the CSV is written as
each publication is scraped and the JSON after each result page, exactly as with the command line. Either way a
stopped or failed job keeps what it collected.

## Project layout

```
run.py                  start the dashboard from here: python run.py [--port N] [users ...]
frontend/               React source (npm run build -> backend/mj_web/static)
backend/
  mj_web/               the server: REST + WebSocket API, and it serves the built page (one port)
  mj_ui/                helpers shared with the desktop app (progress parsing, output check, job config)
  mj_search_selenium.py the scraper (also usable on its own from the command line)
  translate_output.py   English copy of an output file
  tests/web/            dashboard tests
  ui_data/, output/     runtime data (logs, temporary files); git-ignored
  .env, requirements.txt
docs/                   this file
desktop/                the older PySide6 desktop app and its Windows packaging (not used by the dashboard)
```

The API and the page are served by the same process on the same port: nothing else needs to run. The Vite dev
server (`npm run dev`, port 5173) is only for working on the front end and proxies `/api` to the dashboard.

## Architecture

```
React (frontend/) ──HTTP /api──▶ FastAPI (mj_web/api.py) ──▶ JobManager (mj_web/jobs.py)
        ▲                                                         │ one child process at a time
        └─────── WebSocket /ws ◀── progress, logs ◀── reads stdout│
                                                                  ▼
                       python -u mj_ui/child_runner.py mj_search_selenium.py <arguments>
```

- The scraper runs as a child process with an argument list (no shell). Its console output is parsed for
  progress (`mj_ui/progress.py`, shared with the desktop app) and per-window results (`mj_web/windows.py`).
- **One job at a time**: a lock in the server, a lock file with the process id (a second dashboard on the same
  computer is refused too), and an idempotency key on job creation (a double click starts one job).
- **Stop**: a stop file makes `child_runner` raise Ctrl+C inside the scraper, which saves its files, quits
  the browser and exits (also while the browser is still starting). Force stop (offered if that takes over
  20 s) ends the process tree. The scraper and everything it starts run in one Windows job object (a process
  group elsewhere): the job ends when the scraper process ends, even if a driver it started is still running,
  and such leftovers are ended. The browser drivers are started without inheriting the scraper's handles, so
  they cannot hold its output open.
- **After a stop** (or any end), the job page shows **What next**: retry only the incomplete windows, restart
  the whole period, edit the settings and run again (the New Job form, pre-filled), or start a new job. Each
  creates a new job; the stopped one and its records are kept.
- **Pause**: a pause file checked by the scraper at safe points (`safe_point()`): before each publication and
  before each search window. Pausing for long can let the site's session expire; the window is then reported
  as stopped early and can be retried.
- **Skip window**: while the scraper waits for the CAPTCHA, the dashboard sends it Enter, which the command
  line already accepts as "skip this window".
- After scraping, the output file(s) are read back and checked (`mj_ui/output_check.py`), then the optional
  English copy is made with `translate_output.py`.

### Changes to the scraper

Targeted, and inactive unless the dashboard sets the environment variable:

- `safe_point()` waits while the file named by `MJ_PAUSE_FILE` exists (pause support).
- A publication whose details fail to load is retried once before it is saved without details.
- `--json-only` (used by the dashboard when it has a database): only the JSON file is written, record by
  record, and closed when the run ends; no CSV. Without the flag the output is unchanged.

## Completeness rules

Every search window is tracked separately:

| Window status | Counts as complete |
|---|---|
| Complete; No publications | yes |
| Site limit reached (exactly 200 results: the site shows no more per search) | **yes, with a note**: everything the site showed was read; more may exist beyond it |
| Stopped early (a result page did not load) | **no** |
| Skipped; Interrupted; Not run | **no** |

A job is **Completed** when every window is complete (a capped window shows "Complete · site limit (200)" and the
job page explains it), otherwise **Incomplete** (it ran to the end, but windows were skipped or stopped early) or
**Interrupted** (stopped). Repeated rows (the site lists some publications on several result pages) never affect
the status: they are stored once and reported as "repeated". Finished jobs show "*n* / *m* windows complete"
instead of a percentage. **Retry** creates a new job for just the windows not read; for a Completed job with
capped windows, **Search capped windows day by day** (optional) searches those periods one day at a time to look
for publications past the site's limit. Records from retries can be shown together with the original job; exact
duplicates are flagged.

## Geographic filters

The portal's search form filters by **district** (and the islands) only, so that is the only geographic filter
sent to the site. **Municipality** and **parish** are not search options on the portal: the dashboard reads
them from each publication's text ("Distrito: … Concelho: … Freguesia: …") and offers them as filters on the
Extracted Records page only. Publications that do not state them are not matched by those filters.

## API

Every route except the `/api/auth/` sign-in endpoints needs a valid access token (otherwise 401 with
`"auth_required": true`: renew with `POST /api/auth/refresh`, then retry). All changes also require the header `X-MJ-Dashboard: 1` (blocks other websites from
driving the server).

| Method | Path | |
|---|---|---|
| GET | `/api/auth/me` | `{"user", "session"}`, or `{"user": null, "no_users", "refreshable"}` |
| GET | `/api/auth/session` | Session check: 200 `{"authenticated": true, "user", "session"}` (token expiries); 401 `{"authenticated": false, "refreshable"}` |
| POST | `/api/auth/login` | `{"username", "password"}` → access + refresh token cookies |
| POST | `/api/auth/refresh` | Refresh token → new access + refresh tokens (401: sign in again) |
| POST | `/api/auth/logout` | Ends the session (with either token) |
| POST | `/api/auth/password` | `{"current_password", "new_password"}` |
| GET/POST | `/api/users` | Admins: list accounts / create `{"username", "password", "is_admin"}` |
| PATCH/DELETE | `/api/users/{id}` | Admins: `{"password"?, "is_admin"?}` / remove |
| GET | `/api/meta` | Periods, categories, districts, browsers, detected profiles |
| GET/PUT | `/api/settings` | Scraping settings used by every new job, and where data is kept |
| GET | `/api/stats` | Dashboard counts |
| POST | `/api/scraping/preview` | Validate a configuration; windows and time estimate |
| POST | `/api/scraping/jobs` | Start a job (409 if one is running, 422 if invalid) |
| GET | `/api/scraping/jobs` | All jobs, newest first |
| GET/DELETE | `/api/scraping/jobs/{id}` | One job / remove it (`?delete_files=true`) |
| POST | `/api/scraping/jobs/{id}/pause`, `/resume`, `/stop`, `/force-stop`, `/skip-window` | Controls |
| POST | `/api/scraping/jobs/{id}/retry` | `{"mode": "incomplete" \| "all"}` |
| GET | `/api/scraping/jobs/{id}/records` | Search, filter, sort, paginate |
| GET | `/api/scraping/jobs/{id}/records/export` | Filtered records as CSV/JSON |
| GET | `/api/scraping/jobs/{id}/download` | `?format=csv\|json\|zip\|default&lang=pt\|en`: the job's records, each once, in the scraper's exact format |
| GET | `/api/records/summary` | Unique records, publication-date range, jobs, last stored, last cleared |
| GET | `/api/records` | Every stored record once: search, filter, sort, paginate on the server (`page`, `page_size`, `pages`) |
| GET | `/api/records/export` | Every unique record: `?format=csv\|json&lang=pt\|en&date_from=&date_to=`, optionally `q`, `pub_type`, `district`, `municipality`, `sort`, `order` |
| POST | `/api/records/clear` | Admins: `{"username", "password"}` of the signed-in admin → deletes every extracted record |
| GET | `/api/scraping/jobs/{id}/logs` | Console output (`?tail=N` lines) |
| GET | `/api/scraping/jobs/{id}/logs/download` | The complete log as a text file |
| WS | `/ws/scraping/jobs/{id}` | Live job state and log lines |
| WS | `/ws/scraping/events` | Counts and status changes of all jobs |

## Running it on another computer (remote deployment)

The scraper opens a **visible browser on the computer where the server runs**, and the CAPTCHA can only be
solved there. A dashboard opened from another computer can start and watch jobs, but someone has to solve each
CAPTCHA on the server's own screen (for example through remote desktop). There is no way around this that
does not involve bypassing the CAPTCHA, which this project does not do.

For that reason the server listens on `127.0.0.1` only. `--host 0.0.0.0` is possible but prints a warning.
Sign-in is required, but over plain HTTP the password and the session cookie cross the network unencrypted:
if you expose it, put it behind an HTTPS reverse proxy or a VPN, and add the host name it is reached by to
`MJ_WEB_ALLOWED_HOSTS` (comma separated).

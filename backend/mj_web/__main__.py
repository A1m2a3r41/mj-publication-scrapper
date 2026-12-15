"""Start the dashboard, or manage its user accounts.

  python -m mj_web  [--host 127.0.0.1] [--port 8765] [--no-browser] [--no-terminal-logs]   start the dashboard
  python -m mj_web users add NAME [--admin]                               create an account (asks for a password)
  python -m mj_web users passwd NAME                                      set a new password
  python -m mj_web users list | remove NAME
  python -m mj_web db check                                               test the database connection

Everyone signs in with a user name and password. Create the first admin account with `users add NAME --admin`;
admins can then manage accounts on the Settings page. With DATABASE_URL set (in the environment or in .env),
jobs, settings, records and accounts are kept in PostgreSQL; otherwise in local files under ui_data/web/.

The scraper opens a visible browser on the computer this runs on, and you solve the CAPTCHA in that browser, so
run the dashboard on your own computer (see docs/WEB_DASHBOARD.md for remote set-ups).
"""
from __future__ import annotations

import argparse
import getpass
import ipaddress
import os
import sys
import threading
import webbrowser


def _open_store():
    from .store import DatabaseError, make_store
    try:
        return make_store()
    except DatabaseError as e:
        sys.exit(f"{e}\nCheck DATABASE_URL (in .env or the environment), or remove it to use local files instead.")


def _ask_password(from_stdin: bool) -> str:
    from .auth import AuthError, check_password
    if from_stdin:
        pw = sys.stdin.readline().rstrip("\r\n")
    else:
        pw = getpass.getpass("Password: ")
        if getpass.getpass("Repeat the password: ") != pw:
            sys.exit("The passwords do not match.")
    try:
        return check_password(pw)
    except AuthError as e:
        sys.exit(str(e))


def users_main(argv: list[str]) -> int:
    from .auth import AuthError, check_username, hash_password, normalize_username
    ap = argparse.ArgumentParser(prog="python -m mj_web users", description="Manage dashboard sign-in accounts.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add", help="create an account")
    a.add_argument("name")
    a.add_argument("--admin", action="store_true", help="can manage other accounts on the Settings page")
    a.add_argument("--password-stdin", action="store_true", help="read the password from standard input")
    p = sub.add_parser("passwd", help="set a new password (signs the user out everywhere)")
    p.add_argument("name")
    p.add_argument("--password-stdin", action="store_true")
    r = sub.add_parser("remove", help="delete an account")
    r.add_argument("name")
    sub.add_parser("list", help="list the accounts")
    args = ap.parse_args(argv)

    store = _open_store()
    try:
        if args.cmd == "list":
            users = store.list_users()
            if not users:
                print("No accounts yet. Create one with: python -m mj_web users add NAME --admin")
            for u in users:
                print(f"{u['username']:<30} {'admin' if u['is_admin'] else 'user':<6} "
                      f"last sign-in: {u.get('last_login_at') or 'never'}")
            return 0
        if args.cmd == "add":
            try:
                name = check_username(args.name)
            except AuthError as e:
                sys.exit(str(e))
            if store.get_user(name):
                sys.exit(f"The user name {name!r} is taken.")
            first = store.count_users() == 0
            store.create_user(name, hash_password(_ask_password(args.password_stdin)), args.admin or first)
            print(f"Created {'admin ' if args.admin or first else ''}account {name!r}."
                  + (" (The first account is always an admin.)" if first and not args.admin else ""))
            return 0
        user = store.get_user(normalize_username(args.name))
        if not user:
            sys.exit(f"No account named {args.name!r}.")
        if args.cmd == "passwd":
            store.update_user(user["id"], password_hash=hash_password(_ask_password(args.password_stdin)))
            store.delete_user_sessions(user["id"])
            print(f"Password changed for {user['username']!r}; that user is signed out everywhere.")
        elif args.cmd == "remove":
            if user["is_admin"] and not any(u["is_admin"] and u["id"] != user["id"] for u in store.list_users()):
                sys.exit("This is the last admin account: create another admin first.")
            store.delete_user(user["id"])
            print(f"Removed account {user['username']!r}.")
        return 0
    finally:
        store.close()


def db_main(argv: list[str]) -> int:
    from .config import DATABASE_URL
    ap = argparse.ArgumentParser(prog="python -m mj_web db", description="Database tools.")
    ap.add_argument("cmd", choices=["check"])
    ap.parse_args(argv)
    store = _open_store()
    try:
        jobs = store.load_jobs()
        print(f"Storage: {store.kind} ({store.location})")
        print(f"Jobs: {len(jobs)}  accounts: {store.count_users()}  "
              f"jobs with records in the database: {sum(1 for j in jobs if j.get('records_db'))}")
        if not DATABASE_URL:
            print("DATABASE_URL is not set: everything is kept in local files.")
        return 0
    finally:
        store.close()


def serve_main(argv: list[str]) -> None:
    ap = argparse.ArgumentParser(prog="python -m mj_web", description="MJ Publications Scraper — web dashboard. "
                                 "Other commands: `users` (accounts), `db check`.")
    ap.add_argument("--host", default="127.0.0.1",
                    help="address to listen on (default 127.0.0.1: this computer only)")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-browser", action="store_true", help="do not open the dashboard in your browser")
    ap.add_argument("--no-terminal-logs", action="store_true",
                    help="do not show the jobs' console output (and sign-ins) in this terminal")
    a = ap.parse_args(argv)
    try:
        loopback = ipaddress.ip_address(a.host).is_loopback
    except ValueError:
        loopback = a.host == "localhost"
    if not loopback:
        print("WARNING: listening on a non-local address. Sign-in is required, but over plain HTTP passwords and "
              "session cookies cross the network unencrypted: put an HTTPS proxy in front. The scraper's browser "
              "(and its CAPTCHA) still opens on THIS computer. Read docs/WEB_DASHBOARD.md first.")
        os.environ["MJ_WEB_ALLOWED_HOSTS"] = ",".join(filter(None, [os.environ.get("MJ_WEB_ALLOWED_HOSTS"), a.host]))

    import uvicorn

    from . import api
    store = _open_store()  # fail here, with a clear message, rather than inside the server
    api.manager.store = store
    print(f"Storage: {'PostgreSQL ' if store.kind == 'postgres' else 'local files in '}{store.location}")
    if store.count_users() == 0:
        print("No user accounts yet, so nobody can sign in. Create the first admin account with:\n"
              "    python -m mj_web users add NAME --admin")
    if not a.no_terminal_logs:
        from .terminal import terminal
        terminal.start()
        print("Job logs and sign-ins are shown below (turn off with --no-terminal-logs).")
    url = f"http://127.0.0.1:{a.port}/" if loopback else f"http://{a.host}:{a.port}/"
    print(f"Dashboard: {url}  (Ctrl+C to stop; a running job is stopped and its records saved)")
    if not a.no_browser:
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    # one worker: the job manager (and its one-scraper-at-a-time rule) lives in this process
    uvicorn.run(api.app, host=a.host, port=a.port, workers=1, log_level="warning")


SERVER_OPTIONS_WITH_VALUE = ("--host", "--port")


def _command_index(argv: list[str]) -> int | None:
    """Position of a `users` / `db` command, also after server options typed first
    (`python -m mj_web --port 9000 users add NAME`): those options do not apply to it and are ignored."""
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in ("users", "db"):
            return i
        if not a.startswith("-"):
            return None
        i += 2 if a in SERVER_OPTIONS_WITH_VALUE else 1
    return None


def main() -> None:
    argv = sys.argv[1:]
    i = _command_index(argv)
    if i is not None:
        if i:
            print(f"(Ignoring {' '.join(argv[:i])}: server options do not apply to `{argv[i]}`.)")
        sys.exit((users_main if argv[i] == "users" else db_main)(argv[i + 1:]))
    serve_main(argv)


if __name__ == "__main__":
    main()

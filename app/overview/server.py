#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Mert Şenyurt
# SPDX-License-Identifier: Apache-2.0
"""Agentcrowsnest helper: a small local web server for the overview page.

    python3 server.py            # serves http://localhost:47800 (port: $AGENTCROWSNEST_PORT)

It reads what the agent status hook (../hooks/agent-status.py) writes to the state folder
(~/.local/state/agentcrowsnest, or $AGENTCROWSNEST_STATE) and serves:

    GET  /                 the overview page (index.html next to this file)
    GET  /api/health       {"app": "agentcrowsnest", ...}: lets the hook check that the helper runs
    GET  /api/state        all projects, their agent sessions and statuses, and whether they have plans
    GET  /api/plans/<id>   a project's plans from the plans database (?done=N&offset=M: finished plans page by page;
                           ?plan=ID: also that plan, if it's an older finished one), its open decisions (and the
                           decided ones), its things to know and a page of its bugs (?bugs_open=N&bugs_fixed=M;
                           ?bug=N: also that bug), with their totals; decisions and notes the same way
                           (?decisions_open=N&decisions_done=M&decision=N, ?notes=N&note=N)
    GET  /api/search/<id>?q=…  the plan page's search (plans, steps, bugs, decisions, notes; text or an id like bug-4)
    GET  /plans/<id>/      the project's plan page (../plan-page/index.html, reading /api/plans/<id>)
    GET  /p/<id>/<path>    a file from that project's ai-exchange/ folder (relative links on the plan page), sandboxed
    POST /api/forget       {"project": "<id>"}: removes a project from the list
    POST /api/focus        {"session": "<id>"}: brings the session's terminal forward (see focus.py)
    POST /api/open-folder  {"project": "<id>"}: shows the project's ai-exchange/ folder in Finder
    POST /api/update-check checks for a newer Agentcrowsnest now (the Settings panel's Check for updates)
    POST /api/update       fast-forwards this Agentcrowsnest clone (see ../hooks/update_check.py)
    POST /api/start        {"project": "<id>", "agent": "claude"|"codex"|"copilot"}: new terminal in the project, agent started (see start.py)
    POST /api/discuss      {"project", "plan", "step"? | "decision": N | "note": N | "bug": N, "session" | "start": agent}: the
                           Discuss button on the plan page and in the overview's plan window. Notes that the user's next prompt is about that plan, step,
                           open decision, thing to know or bug (discuss/<project id>.json
                           in the state folder; the agent status hook hands it to the agent) and brings the session's
                           terminal forward, or starts an agent in the project. {"project", "cancel": true} drops it
    POST /api/plans/move   {"project", "plan", "after": <plan id> | "first"}: the plan page's drag and drop; moves an
                           upcoming plan in the plans database (like plans.py set-plan --after)
    POST /api/bugs/add     {"project", "text", "files": [...]}: a bug reported on the plan page's Bugs tab (screenshots
                           sent first with /api/upload)
    POST /api/bugs/answer  {"project", "bug", "question", "answer"}: the user's answer to a bug's open question
    POST /api/bugs/delete  {"project", "bug"}: deletes a bug (its GitHub issue stays on GitHub)
    POST /api/bugs/sync    {"project"}: syncs the project's bugs with its GitHub or GitLab issues (issue_sync.py)
    POST /api/upload?project=<id>  a file dropped on the page -> <project>/ai-exchange/inbox/
    POST /api/remote       {"enabled": true|false} switches the remote dashboard, {"new_pin": true} makes a new PIN
    GET  /api/remote-qr    the dashboard's address as a QR code (SVG)

Remote dashboard (off by default, see remote.py): when switched on, a second listener on the network (port 47801)
asks for a 4-digit PIN, then serves only the page, a trimmed status (no folder paths, no messages) and the
projects' plans (/api/plans/<id>); no actions.

Safety: listens on 127.0.0.1 only; answers only requests addressed to localhost/127.0.0.1 on its port
(blocks DNS rebinding); POSTs must come from the overview page itself (Origin check + JSON body);
files are served only from inside a registered project's ai-exchange/ folder, and with a sandbox
Content-Security-Policy, so code from a project can't use the API. Plans come from the plans database (../plans)
as data; the plan page escapes every value, allows only http(s)/mailto/relative links and runs under a
Content-Security-Policy that allows only its own scripts (plan text can come from an agent working in a cloned repo).

The helper is started on demand by the SessionStart hook. It stops itself when no agent session has
been alive and nobody has looked at the page for a while, and it restarts itself when its code changes
(e.g. after `git pull`), so the running helper is always the current version.
"""
import hashlib
import hmac
import json
import mimetypes
import os
import secrets
import socketserver
import subprocess
import sys
import threading
import time
import unicodedata
import urllib.parse
from html import escape as html_escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

VERSION = 1
HERE = Path(__file__).resolve().parent
HOOKS = HERE.parent / "hooks"
PLANS_DIR = HERE.parent / "plans"
PLAN_PAGE = HERE.parent / "plan-page" / "index.html"
sys.path[:0] = [str(HERE), str(HOOKS), str(PLANS_DIR)]
import agentprocs  # noqa: E402  (../hooks/agentprocs.py: finds agent programs in terminals)
import update_check  # noqa: E402  (../hooks/update_check.py: is there a newer Agentcrowsnest?)
import focus  # noqa: E402  (focus.py next to this file)
import start  # noqa: E402  (start.py next to this file)
import issue_sync  # noqa: E402  (issue_sync.py next to this file: bugs <-> GitHub / GitLab issues)
import interrupted  # noqa: E402  (interrupted.py next to this file: turns you stopped)
import bug_tidy  # noqa: E402  (bug_tidy.py next to this file: organizes a reported bug right away)
import remote  # noqa: E402  (remote.py next to this file: the remote dashboard's settings and PIN)
import qr  # noqa: E402  (qr.py next to this file: QR codes for the dashboard's address)
import store as plan_store  # noqa: E402  (../plans/store.py: the plans database)
import names  # noqa: E402  (../hooks/names.py: settings, state folder, helper id)

APP = names.APP
PORT = int(names.env("PORT") or 47800)
STATE = names.state_dir()
SESSIONS = STATE / "sessions"
PROJECTS = STATE / "projects.json"
IDLE_SECONDS = float(names.env("IDLE") or 15 * 60)
UPLOAD_MAX = int(names.env("UPLOAD_MAX") or 500_000_000)  # bytes per dropped file
def _local_host(host):
    """Accept localhost / 127.0.0.1 / ::1 on any port (SSH tunnels may use a different local port)."""
    if not host:
        return False
    name = host.rsplit(":", 1)[0].strip("[]").lower()
    return name in ("localhost", "127.0.0.1", "::1")


def _local_origin(origin):
    """Accept http://localhost:*, http://127.0.0.1:*, http://[::1]:*."""
    if not origin:
        return False
    return any(origin.startswith(p) for p in ("http://localhost:", "http://127.0.0.1:", "http://[::1]:"))

SANDBOX = "sandbox allow-scripts allow-popups allow-popups-to-escape-sandbox"
# The logo as browser and home-screen icons (brand/), on both servers and before the PIN: they show nothing private.
# The pages link them with ?v=N: raise it when the icons change, so browsers fetch them again instead of a cached icon.
ICONS = {"/favicon.svg": ("favicon.svg", "image/svg+xml"), "/favicon.png": ("icon-32.png", "image/png"),
         "/favicon.ico": ("favicon.ico", "image/x-icon"), "/apple-touch-icon.png": ("icon-180.png", "image/png"),
         "/apple-touch-icon-precomposed.png": ("icon-180.png", "image/png")}
PLANS_DONE_PAGE = 10  # finished plans per page on the plan page ("Load more")
BUGS_PAGE, BUGS_FIXED_PAGE = 20, 10  # open and fixed bugs per page on the Bugs tab ("Show more")
ITEMS_PAGE, ITEMS_DONE_PAGE = 20, 10  # open decisions / things to know, and decided ones, per page
PLAN_PAGE_CSP = ("default-src 'none'; script-src 'nonce-{nonce}'; style-src 'unsafe-inline'; connect-src 'self'; "
                 "img-src 'self' data:; base-uri 'none'; form-action 'none'; frame-ancestors 'self'")
# The remote dashboard's PIN page, for devices that haven't signed in yet ({computer}: this computer's name).
LOGIN_PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Agentcrowsnest · PIN</title>
<link rel="icon" href="/favicon.svg?v=2" type="image/svg+xml"><link rel="icon" href="/favicon.png?v=2" type="image/png" sizes="32x32"><link rel="apple-touch-icon" href="/apple-touch-icon.png?v=2">
<script>
  // Appearance (Settings → Appearance): Automatic follows the system, or Light / Dark. Set here, before the page draws,
  // as data-theme on <html>; the dark colours are :root[data-theme="dark"]. The overview, plan page and PIN page share
  // the browser key, and a change in one tab reaches the others. ES5: old Safari has no system dark mode, so Automatic is light there.
  (function () {
    var KEY = 'agentcrowsnest-theme', root = document.documentElement;
    var mq = window.matchMedia ? window.matchMedia('(prefers-color-scheme: dark)') : null;
    function choice() { try { return localStorage.getItem(KEY) || 'auto'; } catch (e) { return 'auto'; } }
    function apply() {
      var c = choice();
      root.setAttribute('data-theme', c === 'dark' || (c !== 'light' && mq && mq.matches) ? 'dark' : 'light');
    }
    apply();
    if (mq && mq.addListener) mq.addListener(apply);
    window.addEventListener('storage', function (e) { if (e.key === KEY || e.key === null) apply(); });
    window.agentcrowsnestTheme = {
      get: choice,
      set: function (c) { try { if (c === 'auto') localStorage.removeItem(KEY); else localStorage.setItem(KEY, c); } catch (e) {} apply(); }
    };
  })();
</script>
<style>
  :root { color-scheme: light; --bg: #f4f4f2; --card: #fcfcfb; --text: #121211; --muted: #6b6a65; --rule: #e3e2de;
    --accent: #2a6fd6; --on-accent: #fff; --warn: #b42318; --brand: #1f3a6e; }
  :root[data-theme="dark"] { color-scheme: dark; --bg: #111110; --card: #1a1a19; --text: #f0efec;
    --muted: #a3a29a; --rule: #2e2e2b; --accent: #5b9cf0; --on-accent: #0b1a2e; --warn: #ff8a80; --brand: #a9c0f5; }
  * { box-sizing: border-box; }
  body { margin: 0; min-height: 100vh; display: grid; place-items: center; padding: 24px 16px; background: var(--bg);
    color: var(--text); font: 16px/1.5 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; }
  form { width: min(360px, 100%); background: var(--card); border: 1px solid var(--rule); border-radius: 16px; padding: 24px; }
  h1 { margin: 0; font-size: 1.375rem; font-weight: 500; }
  h1 b { font-weight: 750; }
  h1 .mark { width: 1.15em; height: 1.15em; vertical-align: -0.22em; margin-right: 0.35em; color: var(--brand); }
  .who { margin: 2px 0 20px; color: var(--muted); font-size: 0.9375rem; overflow-wrap: anywhere; }
  label { display: block; font-weight: 600; font-size: 0.875rem; margin-bottom: 6px; }
  input { width: 100%; font: 600 1.75rem/1 ui-monospace, "SF Mono", Menlo, monospace; letter-spacing: 0.5em; text-align: center;
    padding: 12px 0 12px 0.5em; border: 1px solid var(--rule); border-radius: 12px; background: var(--bg); color: var(--text); }
  input:focus { outline: 2px solid var(--accent); outline-offset: 1px; }
  button { margin-top: 16px; width: 100%; font: inherit; font-weight: 600; padding: 10px; border: 0; border-radius: 10px;
    background: var(--accent); color: var(--on-accent); cursor: pointer; }
  button[disabled] { opacity: 0.6; cursor: default; }
  .msg { min-height: 1.5em; margin: 10px 0 0; color: var(--warn); font-size: 0.875rem; }
  .help { margin: 16px 0 0; color: var(--muted); font-size: 0.8125rem; }
</style></head><body>
<form id="f" method="post" action="/login" autocomplete="off">
  <h1><svg class="mark" viewBox="2 2 60 60" aria-hidden="true"><g fill="currentColor"><path d="M32 2a30 30 0 1 0 0 60a30 30 0 1 0 0-60zM32 7.5a24.5 24.5 0 1 1 0 49a24.5 24.5 0 1 1 0-49z"/><path d="M32 12L47 17L32 22z"/><path d="M29 12h6v47h-6z"/><path d="M21 26h22a3 3 0 0 1 0 6H21a3 3 0 0 1 0-6z"/><path d="M23 31h18l-3.2 11.5a2 2 0 0 1-1.9 1.5h-7.8a2 2 0 0 1-1.9-1.5z"/></g></svg>Agent<b>crowsnest</b></h1>
  <p class="who">{computer}</p>
  <label for="pin">PIN</label>
  <input id="pin" name="pin" type="text" inputmode="numeric" pattern="[0-9]{4}" maxlength="4" autocomplete="one-time-code" required autofocus>
  <button type="submit" id="go">Open dashboard</button>
  <p class="msg" id="msg" role="alert">{error}</p>
  <p class="help">The PIN is in Settings (the gear) on the Agentcrowsnest overview of this computer. This device stays signed in.</p>
</form>
<script>
  // Only conveniences: the form works without this script.
  var pin = document.getElementById('pin');
  pin.addEventListener('input', function () { pin.value = pin.value.replace(/[^0-9]/g, '').slice(0, 4); });
  document.getElementById('f').addEventListener('submit', function () { var b = document.getElementById('go'); setTimeout(function () { b.disabled = true; b.textContent = 'Checking…'; }, 0); });
</script></body></html>"""
last_activity = time.time()  # last page request or live agent session
updating = False  # an update is running (see Handler.update)
last_start = {}  # project id -> time of the last Start, so a double click doesn't open two terminals
START_GAP = 10  # seconds
STARTED = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime())
remote_server = None  # the remote dashboard's listener while it runs (see start_remote)
remote_error = None   # why it couldn't start
remote_lock = threading.Lock()
remote_guard = remote.Guard()  # wrong PINs per address; one PIN check at a time


def project_id(path):
    """A short, stable id for a project folder, used in URLs."""
    return hashlib.sha1(path.encode()).hexdigest()[:10]


def read_json(path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def pid_alive(pid):
    if not isinstance(pid, int) or pid <= 1:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True  # exists, owned by someone else
    return True


def load_projects():
    return (read_json(PROJECTS) or {}).get("projects", {})


def live_sessions(programs=None):
    """Session records whose agent still runs, plus Codex programs that haven't reported yet.

    Files of sessions that died without SessionEnd are removed. Codex runs its hooks from a shared background
    app-server and fires SessionStart only with the first prompt, so a Codex program found in a terminal
    (agentprocs) without a session file shows as 'waiting' right away, with id 'proc-<pid>'. A Codex session
    still tied to the background app-server (no tty) is removed once no Codex program runs in its project.
    """
    programs = agentprocs.codex_terminals() if programs is None else programs
    out = []
    for f in SESSIONS.glob("*.json") if SESSIONS.is_dir() else []:
        rec = read_json(f)
        if not rec:
            continue
        stale_codex = (rec.get("agent") == "codex" and not (rec.get("terminal") or {}).get("tty")
                       and not any(p["project"] == rec.get("project") for p in programs))
        if not pid_alive(rec.get("pid")) or stale_codex:
            f.unlink(missing_ok=True)
            continue
        stopped = interrupted.stopped_at(rec)  # you stopped the turn, and no event said so
        if stopped:
            rec.update(status="waiting", since=stopped)
        out.append(rec)
    known = {rec.get("pid") for rec in out}
    for p in programs:
        if p["pid"] not in known:
            out.append({"agent": "codex", "session": f"proc-{p['pid']}", "project": p["project"], "status": "waiting",
                        "since": p["started"], "started": p["started"], "updated": p["started"], "pid": p["pid"],
                        "terminal": p["terminal"]})
    return out


def find_session(sid):
    """A live session (file or not-yet-reported Codex program) by id, or None."""
    if sid.startswith("proc-"):
        return next((s for s in live_sessions() if s.get("session") == sid), None)
    rec = read_json(SESSIONS / f"{sid}.json")
    return rec if rec and pid_alive(rec.get("pid")) else None


def state():
    global last_activity
    sessions = live_sessions()
    remember_codex(sessions)
    projects = load_projects()
    if sessions:
        last_activity = time.time()
    for rec in sessions:  # a session in a project the list doesn't know yet
        projects.setdefault(rec.get("project", ""), {"name": os.path.basename(rec.get("project", "")), "agent": rec.get("agent")})
    result = []
    marks = plan_marks([p for p in projects if p])
    for path, info in projects.items():
        if not path:
            continue
        pid = project_id(path)
        plans = marks.get(path)
        result.append({
            "id": pid,
            "name": info.get("name") or os.path.basename(path),
            "path": path,
            "agent": info.get("agent"),  # the last agent used here
            "agents": [a for a in info.get("agents") or [] if a != info.get("agent")] + [info.get("agent")] if info.get("agent") else [],  # every agent used here, the last one at the end
            "start_terminal": "iTerm2" if start.terminal_for(info) == "iTerm.app" else "Terminal",
            "last_seen": info.get("last_seen"),
            "missing": not Path(path).is_dir(),
            "plans": plans,
            "sessions": [
                {
                    "id": s.get("session"),
                    "agent": s.get("agent"),
                    "status": s.get("status"),
                    "since": s.get("since"),
                    "started": s.get("started") or s.get("since"),
                    "updated": s.get("updated"),
                    "last_message": s.get("last_message"),  # end of the agent's last reply, for notifications
                    "terminal": (s.get("terminal") or {}).get("app"),
                    "focus": focus.kind(s.get("terminal")),  # 'tab' | 'window' | 'app' | None
                }
                for s in sessions
                if s.get("project") == path
            ],
        })
    return {"app": APP, "version": VERSION, "now": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "projects": result,
            "update": update_check.read_result(), "installed": installed(), "remote": remote_info()}


def plan_marks(paths):
    """{project folder: {"page", "modified"}} for the projects that have plans in the database.

    "modified" changes with every change to the project's plans, so the page knows when to fetch them again."""
    out = {}
    try:
        with plan_store.Store() as db:
            for path in paths:
                if not Path(path).is_dir():
                    continue
                project = db.project(path, create=False)
                if project is None:
                    continue
                # A project with only open decisions, things to know or bugs gets the page too.
                count = db.conn.execute("SELECT (SELECT COUNT(*) FROM plans WHERE project_id = :p)"
                                        " + (SELECT COUNT(*) FROM decisions WHERE project_id = :p)"
                                        " + (SELECT COUNT(*) FROM notes WHERE project_id = :p)"
                                        " + (SELECT COUNT(*) FROM bugs WHERE project_id = :p)",
                                        {"p": project["id"]}).fetchone()[0]
                if count:
                    out[path] = {"page": f"/plans/{project_id(path)}/", "modified": project["updated"]}
    except Exception as e:  # a locked or broken database must not break the overview
        print(f"agentcrowsnest: plans database: {e}", file=sys.stderr)
    return out


def plans_for(pid, query):
    """The answer for /api/plans/<id>: the project's open plans and a page of finished ones, or None."""
    path = next((p for p in load_projects() if project_id(p) == pid), None)
    if not path or not Path(path).is_dir():
        return None
    def number(name, default, low, high):
        try:
            return max(low, min(high, int((query.get(name) or [default])[0])))
        except ValueError:
            return default
    done, offset = number("done", PLANS_DONE_PAGE, 0, 500), number("offset", 0, 0, 100000)
    with plan_store.Store() as db:
        project = db.project(path)
        listing = db.plans(project, done_limit=done, done_offset=offset)
        wanted = (query.get("plan") or [""])[0]
        if wanted and not any(p["id"] == wanted for p in listing["plans"]):
            try:
                listing["extra"] = db.plan(project, wanted)
            except plan_store.PlanError:
                pass
        current = next((p["id"] for p in listing["plans"] if p["status"] == "current"), None)
        def wanted_number(name):
            try:
                return int((query.get(name) or [""])[0])
            except ValueError:
                return None
        extra_bug = wanted_number("bug")
        decision_page = db.decisions_page(project, number("decisions_open", ITEMS_PAGE, 1, 5000),
                                          number("decisions_done", ITEMS_DONE_PAGE, 0, 5000), wanted_number("decision"))
        note_page = db.notes_page(project, number("notes", ITEMS_PAGE, 1, 5000), wanted_number("note"))
        bug_page = db.bugs_page(project, number("bugs_open", BUGS_PAGE, 1, 5000), number("bugs_fixed", BUGS_FIXED_PAGE, 0, 5000), extra_bug)
    info = load_projects().get(path) or {}
    sessions = [{"id": s.get("session"), "agent": s.get("agent"), "status": s.get("status")}
                for s in live_sessions() if s.get("project") == path]
    agents = [a for a in info.get("agents") or [] if a in start.AGENTS] or [info.get("agent") or "claude"]
    return {"project": project["name"], "updated": project["updated"], "current": current, **listing,
            **decision_page, **note_page, **bug_page, "tracker": issue_sync.info(path), "organizing": bug_tidy.busy(path), "sessions": sessions, "agents": agents, "discuss": pending_discuss(pid)}


DISCUSS = STATE / "discuss"
DISCUSS_MINUTES = 10  # a Discuss note waits this long for the next prompt


def pending_discuss(pid):
    """The Discuss note waiting for the project's next prompt (what the plan page shows), or None. An expired note
    is removed."""
    path = DISCUSS / f"{pid}.json"
    note = read_json(path)
    if not isinstance(note, dict):
        return None
    if note.get("expires", 0) < time.time():
        path.unlink(missing_ok=True)
        return None
    return {k: note.get(k) for k in ("plan", "plan_title", "step", "step_title", "item", "agent", "session", "expires")}


def cancel_discuss(pid):
    (DISCUSS / f"{pid}.json").unlink(missing_ok=True)


def save_discuss(pid, path, plan, step, session=None, agent=None, item=None):
    """Note that the user's next prompt in this project is about a plan, a step, or an item (an open decision or a
    thing to know or a bug: {"kind": "decision"|"note"|"bug", "number", "title"}); see agent-status.py, which hands it to the agent
    and removes it. One note per project: a newer click replaces it."""
    DISCUSS.mkdir(parents=True, exist_ok=True)
    note = {"project": path, "plan": plan["id"] if plan else None, "plan_title": plan["title"] if plan else None,
            "step": None, "step_title": None, "item": item,
            "session": session, "agent": agent, "created": time.time(), "expires": time.time() + DISCUSS_MINUTES * 60}
    if step is not None:
        note.update(step=step["number"], step_title=step["title"])
    tmp = DISCUSS / f".{pid}.{os.getpid()}.tmp"
    tmp.write_text(json.dumps(note, indent=2) + "\n")
    os.replace(tmp, DISCUSS / f"{pid}.json")
    return note


def discuss_prefix(plan, step, item):
    """What Discuss types into the session's prompt, so the user sees what the next message is about: the item's
    short name only ("About bug #71: "), without its title."""
    if item:
        if item["kind"] == "github":
            return "About connecting to GitHub: "
        word = {"decision": "open decision", "note": "thing to know", "bug": "bug"}[item["kind"]]
        return f"About {word} #{item['number']}: "
    if step is not None:
        return f"About step {plan['id']}/{step['number']}: "
    return f"About plan {plan['id']}: "


def plan_page(pid):
    """The plan page for a project (the template, with its data address), and the nonce its scripts carry."""
    nonce = secrets.token_urlsafe(16)
    page = PLAN_PAGE.read_text(encoding="utf-8")
    config = json.dumps({"api": f"/api/plans/{pid}", "files": f"/p/{pid}/", "pageSize": PLANS_DONE_PAGE, "project": pid})
    page = page.replace("window.PLAN_SOURCE = null;", f"window.PLAN_SOURCE = {config};", 1)
    page = page.replace("<script>", f'<script nonce="{nonce}">')
    return page, nonce


_installed = (0.0, None)


def installed():
    """This Agentcrowsnest version and commit (asked from git at most every 30 seconds)."""
    global _installed
    if time.time() - _installed[0] > 30:
        _installed = (time.time(), update_check.installed())
    return _installed[1]


def remote_info():
    """The remote dashboard's state for Settings: switched on?, running?, where to reach it."""
    srv = remote_server
    config = remote.load(STATE)
    devices = config.get("devices") if isinstance(config.get("devices"), dict) else {}
    return {"enabled": bool(config.get("enabled")), "running": srv is not None,
            "port": srv.server_address[1] if srv else None, "urls": srv.urls if srv else [],
            "name": srv.name if srv else None, "error": remote_error,
            "pin": config.get("pin") if srv else None,
            "devices": [{"device": d.get("device"), "since": d.get("since")} for d in devices.values() if isinstance(d, dict)],
            "locked": int(config.get("wrong") or 0) >= remote.MAX_WRONG, "max_wrong": remote.MAX_WRONG}


def start_remote():
    """Open the remote dashboard's listener on the network (the remembered port, else the next free one)."""
    global remote_server, remote_error
    with remote_lock:
        if remote_server:
            return True
        config = remote.load(STATE)
        srv = None
        for port in remote.ports(config):
            try:
                srv = Server(("0.0.0.0", port), RemoteHandler)
                break
            except OSError:
                continue
        if not srv:
            remote_error = "No free port for the remote dashboard (tried 47801 to 47820)."
            return False
        port = srv.server_address[1]
        srv.urls, srv.name = remote.urls(port), remote.computer_name()
        if config.get("port") != port:
            remote.save(STATE, {**config, "port": port})
        remote_server, remote_error = srv, None
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        return True


def stop_remote():
    global remote_server, remote_error
    with remote_lock:
        srv, remote_server, remote_error = remote_server, None, None
    if srv:
        srv.shutdown()
        srv.server_close()


def switch_remote(enabled):
    with remote_lock:
        config = {**remote.load(STATE), "enabled": bool(enabled)}
        remote.save(STATE, remote.ensure(config) if enabled else config)
    if enabled:
        start_remote()
    else:
        stop_remote()
    return remote_info()


def new_remote_pin():
    with remote_guard.lock:
        remote.save(STATE, remote.new_pin(remote.ensure(remote.load(STATE))))
    remote_guard.wrong.clear()
    return remote_info()


def forget(pid):
    """Remove a project from projects.json (the hook adds it again when an agent starts there)."""
    import fcntl

    STATE.mkdir(parents=True, exist_ok=True)
    with open(STATE / ".projects.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        data = read_json(PROJECTS) or {}
        projects = data.get("projects", {})
        keep = {p: v for p, v in projects.items() if project_id(p) != pid}
        if len(keep) == len(projects):
            return False
        data["projects"] = keep
        tmp = PROJECTS.with_name(f".projects.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(data, indent=2) + "\n")
        os.replace(tmp, PROJECTS)
        return True


def remember_codex(sessions):
    """Note in projects.json that Codex ran in a project, for Codex programs the hooks haven't reported.

    Codex fires its first hook only with the first prompt, so starting codex and quitting right away would
    otherwise leave the project marked as Claude Code (and its Start button would start Claude).
    """
    procs = [s for s in sessions if str(s.get("session", "")).startswith("proc-")]
    projects = load_projects()
    def known(entry):
        return entry.get("agent") == "codex" and "codex" in (entry.get("agents") or [])

    if all(not s["project"] or known(projects.get(s["project"]) or {}) for s in procs):
        return
    import fcntl

    with open(STATE / ".projects.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        data = read_json(PROJECTS) or {}
        projects = data.setdefault("projects", {})
        for s in procs:
            if not s["project"]:
                continue
            entry = projects.setdefault(s["project"], {"name": os.path.basename(s["project"]),
                                                       "added": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
            used = entry.setdefault("agents", [entry["agent"]] if entry.get("agent") else [])
            entry["agent"] = "codex"
            if "codex" not in used:
                used.append("codex")
            entry["last_seen"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            app = (s.get("terminal") or {}).get("app")
            if app in ("iTerm.app", "Apple_Terminal"):
                entry["terminal"] = app
        tmp = PROJECTS.with_name(f".projects.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(data, indent=2) + "\n")
        os.replace(tmp, PROJECTS)


def exchange_file(pid, rel):
    """The file at rel inside the project's ai-exchange/ folder, or None if it's not there or not inside it."""
    for path in load_projects():
        if project_id(path) == pid:
            root = (Path(path) / "ai-exchange").resolve()
            target = (root / rel).resolve()
            if target != root and root in target.parents and target.is_file():
                return target
    return None


def focus_session(sid):
    """Bring a session's terminal to the front: (status code, answer)."""
    if not sid or not all(c.isalnum() or c in "-_" for c in sid):
        return 400, {"error": "bad session"}
    record = find_session(sid)
    if not record:
        return 404, {"error": "This session has ended."}
    try:
        note = focus.focus(record)
    except focus.FocusError as e:
        return 409, {"error": str(e)}
    except Exception:
        return 500, {"error": "Focus failed."}
    return 200, {"ok": True, "note": note}


def move_step_order(body):
    """{project, plan, step: N, after: M} moves a todo step within its plan (after=0 means first)."""
    pid = str(body.get("project", ""))
    path = next((p for p in load_projects() if project_id(p) == pid), None) if is_pid(pid) else None
    plan_ref = body.get("plan")
    step_num = body.get("step")
    after = body.get("after")
    if not path or not isinstance(plan_ref, str) or not isinstance(step_num, int) or not isinstance(after, int):
        return 400, {"error": "bad request"}
    try:
        with plan_store.Store() as db:
            project = db.project(path)
            db.move_step(project, plan_ref, step_num, after)
    except plan_store.PlanError as e:
        return 409, {"error": str(e)}
    return 200, {"ok": True}


def move_plan(body):
    """The plan page's drag and drop: {project, plan, after: <plan id> | "first"} moves an upcoming plan (status
    future) in the plans database, the same as `plans.py set-plan PLAN --after X / --first`."""
    pid, slug, after = str(body.get("project", "")), body.get("plan"), body.get("after")
    path = next((p for p in load_projects() if project_id(p) == pid), None) if is_pid(pid) else None
    if not path or not isinstance(slug, str) or not isinstance(after, str) or not after:
        return 400, {"error": "bad request"}
    try:
        with plan_store.Store() as db:
            project = db.project(path)
            if db.plan(project, slug)["status"] != "future":
                return 409, {"error": "Only upcoming plans can be moved."}
            db.update_plan(project, slug, {"after": after})
    except plan_store.PlanError as e:
        return 409, {"error": str(e)}
    return 200, {"ok": True}


def search_project(pid, query):
    """/api/search/<id>?q=…: the plan page's search over the project's plans, steps, bugs, decisions and notes."""
    path = next((p for p in load_projects() if project_id(p) == pid), None) if is_pid(pid) else None
    if not path:
        return 404, {"error": "Unknown project."}
    text = ((query.get("q") or [""])[0])[:200]
    try:
        with plan_store.Store() as db:
            return 200, {"query": text, "results": db.search(db.project(path), text)}
    except Exception:
        return 500, {"error": "The plans database couldn’t be read."}


def bug_project(body):
    """The project folder a bug request names, or None."""
    pid = str(body.get("project", ""))
    return next((p for p in load_projects() if project_id(p) == pid), None) if is_pid(pid) else None


def report_bug(body):
    """The Bugs tab's form: {project, text, files: ["ai-exchange/inbox/<name>", ...]} (files sent first with
    /api/upload). Saved as a new bug in the user's own words; an agent organizes it later (plans.py tidy-bug)."""
    path = bug_project(body)
    text, files = body.get("text"), body.get("files") or []
    if not path or not isinstance(text, str) or not isinstance(files, list):
        return 400, {"error": "bad request"}
    text = text.strip()[:5000]
    if not text:
        return 400, {"error": "Describe the bug first."}
    pid = project_id(path)
    keep = []
    for f in files[:20]:
        if isinstance(f, str) and f.startswith("ai-exchange/inbox/") and exchange_file(pid, f[len("ai-exchange/"):]):
            keep.append(f)
    first, _, rest = text.partition("\n")
    first = first.strip()
    if len(first) <= 90:  # the first line is the title, the rest the detail
        title, detail = first, rest.strip() or None
    else:
        title, detail = first[:90].rsplit(" ", 1)[0] + "…", text
    try:
        with plan_store.Store() as db:
            bug = db.add_bug(db.project(path), title, detail, reported=text, files=keep)
    except plan_store.PlanError as e:
        return 409, {"error": str(e)}
    bug["organizing"] = bug_tidy.start(path, bug, plan_store)  # a short Claude Code run tidies it up now
    return 200, bug


def delete_bug(body):
    """The Bugs tab's Delete: {project, bug}. Returns the deleted bug, with its GitHub issue (which stays on GitHub)."""
    path = bug_project(body)
    if not path or not isinstance(body.get("bug"), int):
        return 400, {"error": "bad request"}
    try:
        with plan_store.Store() as db:
            return 200, db.delete_bug(db.project(path), body["bug"])
    except plan_store.PlanError as e:
        return 409, {"error": str(e)}


def sync_issues(body):
    """The Bugs tab's Sync with GitHub / GitLab: {project}. Syncs the project's bugs with its issues (issue_sync.py;
    never deletes anything) and says what happened."""
    path = bug_project(body)
    if not path:
        return 400, {"error": "bad request"}
    try:
        return 200, issue_sync.sync(path, plan_store)
    except issue_sync.SyncError as e:
        return 409, {"error": str(e)}
    except Exception as e:  # an unexpected answer from gh or the database
        return 500, {"error": f"The sync stopped: {e}"}


def answer_bug(body):
    """An answer to a bug's open question: {project, bug, question, answer} (an empty answer takes it back)."""
    path = bug_project(body)
    number, question, answer = body.get("bug"), body.get("question"), body.get("answer")
    if not path or not isinstance(number, int) or not isinstance(question, int) or not isinstance(answer, str):
        return 400, {"error": "bad request"}
    try:
        with plan_store.Store() as db:
            bug = db.answer_bug(db.project(path), number, question, answer[:2000])
    except plan_store.PlanError as e:
        return 409, {"error": str(e)}
    return 200, bug


def is_pid(text):
    return len(text) == 10 and all(c in "0123456789abcdef" for c in text)


class Handler(BaseHTTPRequestHandler):
    server_version = "agentcrowsnest"
    sys_version = ""

    def log_message(self, fmt, *args):
        pass  # quiet: no request log

    def send(self, code, body=b"", ctype="application/json", sandbox=False, headers=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        if not (headers and "Cache-Control" in headers):
            self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "SAMEORIGIN")
        if sandbox:
            # Project files (ai-exchange/) come from the projects, e.g. a cloned repo, so they are not trusted.
            # A sandboxed page gets its own anonymous origin: it can't read the helper's API or use Focus/Forget.
            self.send_header("Content-Security-Policy", SANDBOX)
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def host_ok(self):
        if _local_host(self.headers.get("Host")):
            return True
        self.send(403, {"error": "wrong host"})
        return False

    def do_GET(self):
        global last_activity
        if not self.host_ok():
            return
        path = urllib.parse.urlsplit(self.path).path
        if path == "/api/health":
            return self.send(200, {"app": APP, "version": VERSION, "pid": os.getpid(), "started": STARTED})
        if path in ICONS:
            return self.send_icon(path)
        last_activity = time.time()
        if path == "/api/state":
            return self.send(200, state())
        if path == "/api/remote-qr":
            srv = remote_server
            if not srv or not srv.urls:
                return self.send(404, {"error": "the remote dashboard is off"})
            return self.send(200, qr.svg(srv.urls[0]), "image/svg+xml")
        if path in ("/", "/index.html"):
            page = HERE / "index.html"
            if page.is_file():
                return self.send(200, page.read_bytes(), "text/html; charset=utf-8")
            return self.send(200, "<!doctype html><title>Agentcrowsnest</title><p>The overview page isn't built yet. "
                                  "See <a href='/api/state'>/api/state</a>.", "text/html; charset=utf-8")
        if path.startswith("/p/"):
            parts = urllib.parse.unquote(path[3:]).split("/", 1)
            if len(parts) == 2 and parts[1]:
                target = exchange_file(parts[0], parts[1])
                if target:
                    ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
                    if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
                        ctype += "; charset=utf-8"
                    return self.send(200, target.read_bytes(), ctype, sandbox=True)
        if path.startswith("/api/plans/"):
            return self.send_plans(path[len("/api/plans/"):])
        if path.startswith("/api/search/"):
            return self.send(*search_project(path[len("/api/search/"):], urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)))
        if path.startswith("/plans/"):
            pid = path[len("/plans/"):].strip("/")
            if is_pid(pid) and any(project_id(p) == pid for p in load_projects()):
                page, nonce = plan_page(pid)
                return self.send(200, page, "text/html; charset=utf-8",
                                 headers={"Content-Security-Policy": PLAN_PAGE_CSP.format(nonce=nonce)})
        self.send(404, {"error": "not found"})

    def send_icon(self, path):
        name, ctype = ICONS[path]
        icon = HERE / "brand" / name
        if not icon.is_file():
            return self.send(404, {"error": "not found"})
        return self.send(200, icon.read_bytes(), ctype, headers={"Cache-Control": "max-age=86400"})

    def send_plans(self, pid):
        if not is_pid(pid):
            return self.send(404, {"error": "not found"})
        try:
            data = plans_for(pid, urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query))
        except Exception:
            return self.send(500, {"error": "The plans database couldn’t be read."})
        return self.send(200, data) if data else self.send(404, {"error": "Unknown project."})

    def do_POST(self):
        global last_activity
        if not self.host_ok():
            return
        path = urllib.parse.urlsplit(self.path).path
        ctype = self.headers.get("Content-Type") or ""
        # Only the overview page itself: its Origin, and a content type other sites can't send without a
        # CORS preflight (which the helper never answers).
        wanted = "application/octet-stream" if path == "/api/upload" else "application/json"
        if not _local_origin(self.headers.get("Origin")) or not ctype.startswith(wanted):
            return self.send(403, {"error": "only the overview page may do this"})
        if path == "/api/upload":
            last_activity = time.time()
            return self.upload()
        try:
            length = min(int(self.headers.get("Content-Length") or 0), 10_000)
            body = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            return self.send(400, {"error": "bad request"})
        if path == "/api/update":
            return self.update()
        if path == "/api/update-check":
            return self.update_check()
        if path == "/api/forget":
            return self.send(200 if forget(str(body.get("project", ""))) else 404, {})
        if path == "/api/focus":
            return self.send(*focus_session(str(body.get("session", ""))))
        if path == "/api/discuss":
            return self.discuss(body)
        if path == "/api/plans/move":
            return self.send(*move_plan(body))
        if path == "/api/plans/move-step":
            return self.send(*move_step_order(body))
        if path == "/api/bugs/add":
            return self.send(*report_bug(body))
        if path == "/api/bugs/answer":
            return self.send(*answer_bug(body))
        if path == "/api/bugs/delete":
            return self.send(*delete_bug(body))
        if path == "/api/bugs/sync":
            return self.send(*sync_issues(body))
        if path == "/api/start":
            return self.start_agent(str(body.get("project", "")), str(body.get("agent", "")))
        if path == "/api/open-folder":
            return self.open_folder(str(body.get("project", "")))
        if path == "/api/remote":
            if body.get("new_pin") is True:
                return self.send(200, new_remote_pin())
            if not isinstance(body.get("enabled"), bool):
                return self.send(400, {"error": "bad request"})
            info = switch_remote(body["enabled"])
            return self.send(200 if not body["enabled"] or info["running"] else 409, info)
        self.send(404, {"error": "not found"})


    def update(self):
        """The Update button: fast-forward the Agentcrowsnest clone (update_check.apply)."""
        global updating, _installed
        updating = True  # the watchdog waits with its restart until the answer is sent
        try:
            result = update_check.apply()
            _installed = (0.0, None)  # the version and commit changed
            self.send(200 if result.get("updated") else 409, result)
        finally:
            updating = False

    def update_check(self):
        """Check for updates now: same as the background check, but right away. Answers the result and the installed version."""
        global _installed
        result = update_check.check_now()
        _installed = (0.0, None)  # read the version again (the clone may have changed by hand)
        self.send(200 if result.get("status") != "error" else 502, {"update": result, "installed": installed()})

    def discuss(self, body):
        """The Discuss button: note the plan or step for the next prompt, then focus the session or start an agent."""
        pid = str(body.get("project", ""))
        path = next((p for p in load_projects() if project_id(p) == pid), None)
        if not path or not Path(path).is_dir():
            return self.send(404, {"error": "Unknown project."})
        if body.get("cancel") is True:
            cancel_discuss(pid)
            return self.send(200, {"ok": True})
        plan = step = item = None
        kind = next((k for k in ("decision", "note", "bug") if body.get(k) is not None), None)
        if body.get("github") is True:  # Connect to GitHub on the Bugs tab: an agent sets it up with the user
            item = {"kind": "github", "number": 0, "title": "Connect this project to GitHub"}
            kind = "github"
        try:
            with plan_store.Store() as db:
                project = db.project(path, create=False)
                if project is None:
                    raise plan_store.PlanError("This project has no plans.")
                if kind == "github":
                    pass
                elif kind:
                    items = db.decisions(project) if kind == "decision" else db.notes(project) if kind == "note" else db.bugs(project)
                    found = next((i for i in items if i["number"] == body.get(kind)), None)
                    if found is None:
                        word = {"decision": "open decision", "note": "thing to know", "bug": "open bug"}[kind]
                        return self.send(404, {"error": f"That {word} isn’t there any more."})
                    item = {"kind": kind, "number": found["number"], "title": found["title"]}
                else:
                    plan = db.plan(project, str(body.get("plan") or ""))
        except plan_store.PlanError:
            return self.send(404, {"error": "That plan isn’t there any more."})
        if plan is not None and body.get("step") is not None:
            step = next((s for s in plan["steps"] or [] if s["number"] == body.get("step")), None)
            if step is None:
                return self.send(404, {"error": "That step isn’t there any more."})
        sid, agent = body.get("session"), body.get("start")
        if sid:
            record = find_session(str(sid))
            if not record or record.get("project") != path:
                return self.send(404, {"error": "This session has ended."})
            save_discuss(pid, path, plan, step, session=str(sid), agent=record.get("agent"), item=item)
            code, answer = focus_session(str(sid))
            if code != 200:  # the note stays: the next prompt in that session still gets it
                answer = {**answer, "saved": True}
            else:  # iTerm2 and tmux: the prompt starts with what the message is about (Enter isn't pressed)
                answer = {**answer, "typed": focus.type_text(record, discuss_prefix(plan, step, item))}
            return self.send(code, answer)
        if agent:
            if agent not in start.AGENTS:
                return self.send(400, {"error": "Unknown agent."})
            save_discuss(pid, path, plan, step, agent=agent, item=item)
            return self.start_agent(pid, agent)
        return self.send(400, {"error": "Pick an agent."})

    def open_folder(self, pid):
        """The Folder button: shows the project's ai-exchange/ in Finder (created if missing)."""
        import subprocess

        project = next((p for p in load_projects() if project_id(p) == pid), None)
        if not project:
            return self.send(404, {"error": "Unknown project."})
        if not Path(project).is_dir():
            return self.send(404, {"error": "The project folder doesn't exist any more."})
        folder = Path(project) / "ai-exchange"
        if folder.is_symlink() and not folder.resolve().is_relative_to(Path(project).resolve()):
            return self.send(409, {"error": "ai-exchange/ in this project is a link to somewhere else."})
        folder.mkdir(exist_ok=True)
        opener = ["open", "--"] if sys.platform == "darwin" else ["xdg-open"]
        try:
            subprocess.run([*opener, str(folder)], timeout=10, check=True, capture_output=True)
        except (OSError, subprocess.SubprocessError):
            return self.send(500, {"error": "Couldn’t open the folder."})
        return self.send(200, {"ok": True})

    def start_agent(self, pid, agent):
        projects = load_projects()
        project = next((p for p in projects if project_id(p) == pid), None)
        if not project:
            return self.send(404, {"error": "Unknown project."})
        agent = agent or projects[project].get("agent") or "claude"
        if agent not in start.AGENTS:
            return self.send(400, {"error": "Unknown agent."})
        if time.time() - last_start.get(pid, 0) < START_GAP:
            return self.send(429, {"error": "Already starting."})
        last_start[pid] = time.time()
        try:
            name = start.start(project, agent, projects[project])
        except focus.FocusError as e:
            last_start.pop(pid, None)
            return self.send(409, {"error": str(e)})
        except Exception:
            last_start.pop(pid, None)
            return self.send(500, {"error": "Start failed."})
        return self.send(200, {"ok": True, "terminal": name})

    def upload(self):
        """POST /api/upload?project=<id>, body = the file, X-File-Name = its name (URL-encoded).
        Saves it as <project>/ai-exchange/inbox/<name>; an existing file is never overwritten."""
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
        pid = (query.get("project") or [""])[0]
        project = next((p for p in load_projects() if project_id(p) == pid), None)
        if not project or not Path(project).is_dir():
            return self.send(404, {"error": "Unknown project."})
        try:
            length = int(self.headers.get("Content-Length") or -1)
        except ValueError:
            length = -1
        if length < 0:
            return self.send(411, {"error": "The file size is missing."})
        if length > UPLOAD_MAX:
            return self.send(413, {"error": f"Too big: files up to {UPLOAD_MAX // 1_000_000} MB."})
        name = safe_file_name(self.headers.get("X-File-Name") or "")
        inbox = inbox_folder(project)
        if inbox is None:
            return self.send(409, {"error": "ai-exchange/ in this project is a link to somewhere else; not writing there."})
        tmp = inbox / f".upload-{os.getpid()}-{threading.get_ident()}.part"
        try:
            with open(tmp, "wb") as out:
                left = length
                while left:
                    chunk = self.rfile.read(min(left, 1 << 20))
                    if not chunk:
                        raise ConnectionError("upload cut off")
                    out.write(chunk)
                    left -= len(chunk)
            final = claim_name(inbox, name)
            os.replace(tmp, final)
        except (OSError, ConnectionError):
            tmp.unlink(missing_ok=True)
            return self.send(400, {"error": "The upload didn't complete."})
        rel = final.relative_to(Path(project).resolve()).as_posix()
        return self.send(200, {"name": final.name, "path": rel, "size": length})


def safe_file_name(raw):
    """A plain file name from what the browser sent: no folders, no hidden-file dot, no control characters."""
    name = unicodedata.normalize("NFC", urllib.parse.unquote(raw))
    name = name.replace("\\", "/").split("/")[-1]
    name = "".join(c for c in name if c.isprintable()).strip().lstrip(".").strip()
    if len(name) > 180:
        stem, dot, ext = name.rpartition(".")
        name = (stem[:170] + "." + ext[:9]) if dot and len(ext) <= 9 else name[:180]
    return name or "file"


def inbox_folder(project):
    """<project>/ai-exchange/inbox/, created if needed; None if it would lead outside the project (a symlink)."""
    root = Path(project).resolve()
    inbox = Path(project) / "ai-exchange" / "inbox"
    for p in (inbox.parent, inbox):
        if p.is_symlink():
            return None
    inbox.mkdir(parents=True, exist_ok=True)
    resolved = inbox.resolve()
    return resolved if root in resolved.parents else None


def claim_name(folder, name):
    """A path in folder for name that doesn't exist yet ('photo.png', else 'photo (2).png', ...), reserved
    by creating it, so two uploads at once never pick the same name."""
    stem, dot, ext = name.rpartition(".")
    if not dot or not stem:
        stem, ext = name, ""
    for n in range(1, 1000):
        candidate = folder / (name if n == 1 else f"{stem} ({n}){'.' + ext if ext else ''}")
        try:
            os.close(os.open(candidate, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644))
            return candidate
        except FileExistsError:
            continue
    raise OSError("no free file name")


class RemoteHandler(Handler):
    """The remote dashboard's listener (on the network, only while switched on): view-only, behind a PIN.

    Without a valid device cookie it serves only the PIN page and POST /login (a plain form, no script needed). Signed in, it serves the page,
    a trimmed status (remote.trim) and each project's plans (/api/plans/<id>). No project files, no
    actions, no uploads. Answers only to addresses and .local names (remote.host_ok: blocks DNS rebinding)."""

    def end_headers(self):
        # same-origin, not no-referrer: with no-referrer browsers send "Origin: null" on form posts, and the
        # PIN form's Origin check would refuse every login. Other sites still get no referrer.
        self.send_header("Referrer-Policy", "same-origin")
        super().end_headers()

    def device(self, config):
        """The signed-in device id from the cookie, or None."""
        import http.cookies
        try:
            jar = http.cookies.SimpleCookie(self.headers.get("Cookie") or "")
        except http.cookies.CookieError:
            return None
        morsel = jar.get(remote.cookie_name(config)) if config.get("secret") else None
        return remote.check_token(config, morsel.value) if morsel else None

    def do_GET(self):
        global last_activity
        if not remote.host_ok(self.headers.get("Host")):
            return self.send(403, {"error": "wrong host"})
        path = urllib.parse.urlsplit(self.path).path
        if path in ICONS:
            return self.send_icon(path)
        config = remote.load(STATE)
        signed_in = self.device(config) is not None
        if path in ("/", "/index.html"):
            if not signed_in:
                return self.login_page(200, "")
            page = (HERE / "index.html").read_bytes().replace(b"<html ", b"<html data-remote ", 1)  # view only
            return self.send(200, page, "text/html; charset=utf-8")
        if not signed_in:
            return self.send(401, {"error": "sign in with the PIN"})
        if path == "/api/state":
            last_activity = time.time()  # a dashboard that is open keeps the helper running
            data = remote.trim(state())
            data["computer"] = remote_server.name if remote_server else None
            return self.send(200, data)
        if path.startswith("/api/plans/"):
            last_activity = time.time()
            return self.send_plans(path[len("/api/plans/"):])
        self.send(404, {"error": "not found"})

    def login_page(self, code, error):
        name = html_escape(remote_server.name if remote_server else "this computer")
        page = LOGIN_PAGE.replace("{computer}", name).replace("{error}", html_escape(error))
        return self.send(code, page, "text/html; charset=utf-8")

    def do_POST(self):
        host = self.headers.get("Host")
        if not remote.host_ok(host):
            return self.send(403, {"error": "wrong host"})
        path = urllib.parse.urlsplit(self.path).path
        if path != "/login":
            return self.send(404, {"error": "not found"})
        # Only the PIN page itself: a form sent from this address. Browsers add Origin to every form POST; when
        # privacy settings make it "null", Sec-Fetch-Site (set by the browser, not by pages) must say same-origin.
        origin = self.headers.get("Origin")
        same = origin == f"http://{host}" or \
            (origin in (None, "null") and self.headers.get("Sec-Fetch-Site") == "same-origin")
        if not same or \
                not (self.headers.get("Content-Type") or "").startswith("application/x-www-form-urlencoded"):
            return self.login_page(403, "Please open the dashboard’s address directly and try again.")
        try:
            length = min(int(self.headers.get("Content-Length") or 0), 1000)
            form = urllib.parse.parse_qs(self.rfile.read(length).decode("utf-8", "replace"))
        except ValueError:
            return self.login_page(400, "Please try again.")
        pin = (form.get("pin") or [""])[0].strip()
        address = self.client_address[0]
        with remote_guard.lock:  # one PIN check at a time, including the wait after a wrong one
            config = remote.load(STATE)
            if not config.get("pin") or not remote_server:
                return self.login_page(503, "The dashboard is switched off.")
            wrong = int(config.get("wrong") or 0)
            if wrong >= remote.MAX_WRONG:
                return self.login_page(423, "Too many wrong PINs. Make a new PIN in Settings on the computer.")
            wait = remote_guard.locked_for(address)
            if wait:
                return self.login_page(429, f"Too many wrong PINs from this device. Try again in {wait // 60 + 1} min.")
            if hmac.compare_digest(pin, config["pin"]):
                remote_guard.passed(address)
                device = secrets.token_hex(8)
                devices = config.get("devices") if isinstance(config.get("devices"), dict) else {}
                devices[device] = {"since": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                                   "device": remote.device_label(self.headers.get("User-Agent"))}
                remote.save(STATE, {**config, "devices": devices})
                token = remote.make_token({**config, "devices": devices}, device)
                cookie = (f"{remote.cookie_name(config)}={token}; Path=/; Max-Age={remote.COOKIE_DAYS * 86400}; "
                          "HttpOnly; SameSite=Lax")
                # 303: the browser opens the dashboard with a plain GET (no "send the form again?" on reload).
                return self.send(303, b"", "text/plain", headers={"Set-Cookie": cookie, "Location": "/"})
            remote.save(STATE, {**config, "wrong": wrong + 1})
            remote_guard.failed(address)
            time.sleep(remote.WRONG_DELAY)
            return self.login_page(401, "Wrong PIN.")


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def server_bind(self):
        # HTTPServer.server_bind looks up the machine's network name (socket.getfqdn), which can stall
        # for seconds. The helper only serves localhost, so skip it.
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = "localhost", self.server_address[1]


def moved_to():
    """(python, server.py) of another installed version when ~/.local/share/agentcrowsnest/current now points to a
    different folder than the one this helper runs from (a binary release was updated), else None."""
    current = Path.home() / ".local" / "share" / "agentcrowsnest" / "current"
    try:
        target = current.resolve(strict=True)
    except OSError:
        return None
    script = target / "app" / "overview" / "server.py"
    if target == HERE.parent.parent or not script.exists():
        return None
    python = target / "python" / "bin" / "python3"
    return (str(python) if python.exists() else sys.executable), str(script)


def new_code_loads(python=None, folder=None):
    """Whether the helper's code on disk imports cleanly (checked in a separate Python, without starting it)."""
    try:
        done = subprocess.run([python or sys.executable, "-c", "import sys; sys.argv = ['check']; import server"], cwd=str(folder or HERE),
                              capture_output=True, timeout=20, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
        return done.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def watchdog(server):
    """Stop when idle; restart when the helper's code changes (e.g. after git pull)."""
    def code_version():
        # Every file the helper imports, also the plans database code: a newer store.py can upgrade plans.db (any
        # agent's plans command does), and the older code still running would then refuse to read it.
        files = [*HERE.glob("*.py"), *PLANS_DIR.glob("*.py"), HOOKS / "agentprocs.py", HOOKS / "update_check.py", HOOKS / "names.py"]
        return [(str(p), p.stat().st_mtime) for p in sorted(files) if p.exists()]

    started = code_version()
    while True:
        time.sleep(2)
        try:
            moved = moved_to() if not updating else None
            if moved and new_code_loads(moved[0], Path(moved[1]).parent):
                server.restart = moved  # the new version's own Python and server.py
                server.shutdown()
                return
            now_version = code_version()
            if now_version != started and not updating:
                # Only switch to code that loads: files can be half-changed (an update, or an edit in progress),
                # and a helper that restarted into broken code would just stop. Else keep running and look again.
                if new_code_loads():
                    server.restart = True
                    server.shutdown()
                    return
                time.sleep(3)
        except OSError:
            pass
        if time.time() - last_activity > IDLE_SECONDS and not live_sessions():
            server.shutdown()
            return


def main():
    try:
        server = Server(("127.0.0.1", PORT), Handler)
    except OSError:
        return  # the port is taken: most likely another helper already runs
    server.restart = False
    threading.Thread(target=watchdog, args=(server,), daemon=True).start()
    if remote.load(STATE).get("enabled"):
        start_remote()
    server.serve_forever()
    stop_remote()
    server.server_close()
    if server.restart:
        python, script = server.restart if isinstance(server.restart, tuple) else (sys.executable, str(Path(__file__).resolve()))
        os.execv(python, [python, script] + sys.argv[1:])


if __name__ == "__main__":
    main()

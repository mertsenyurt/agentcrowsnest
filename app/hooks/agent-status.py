#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Mert Şenyurt
# SPDX-License-Identifier: Apache-2.0
"""Agent status hook: records whether an agent session is working, needs you, or is waiting.

Called by Claude Code and Codex CLI hooks with the hook's JSON on stdin:
    agent-status.py claude      # or: agent-status.py codex

It keeps one small JSON file per session in the state folder
(~/.local/state/agentcrowsnest/sessions/<session id>.json, or $AGENTCROWSNEST_STATE),
plus projects.json with every project an agent has run in. The overview page reads these.
On SessionStart it also starts the overview helper (../overview/server.py) if it isn't running, and
the update check (update_check.py) in the background when it is due.

Rules: never block or fail the agent. Every problem exits 0 quietly, and nothing is printed,
so a PermissionRequest hook leaves the decision to the normal permission prompt. The one exception is
SessionStart, where the agent gets a few lines of context:
- where the project's plans stand (the plan and step in progress, open decisions), from the plans database
  (../plans/store.py), so a new session knows what the work is without being told;
- when a newer Agentcrowsnest is waiting, one line so it can tell you (once per update).
And on UserPromptSubmit, when the user clicked Discuss on the plan page (../plan-page, POST /api/discuss in
../overview/server.py): which plan or step the prompt is about. The note is used once, by the session it was meant for.
"""
import fcntl
import json
import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import agentprocs  # noqa: E402  (agentprocs.py next to this file)
import names  # noqa: E402  (names.py next to this file: settings, state folder, helper id)

STATE = names.state_dir()
SESSIONS = STATE / "sessions"
PROJECTS = STATE / "projects.json"

# Notification types that mean "the agent is waiting for an answer from you".
ASKING = {"permission_prompt", "elicitation_dialog", "elicitation_url_dialog", "agent_needs_input"}
AGENT_NAMES = ("claude", "codex", "copilot")


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


COPILOT_EVENTS = {"permissionRequest": "PermissionRequest", "notification": "Notification"}


def context_output(agent, event, text):
    """The hook's answer that adds text to the agent's context. Copilot CLI reads only a plain additionalContext
    (tested with Copilot CLI 1.0.115, for SessionStart and UserPromptSubmit); Claude Code and Codex read
    hookSpecificOutput."""
    if agent == "copilot":
        return {"additionalContext": text}
    return {"hookSpecificOutput": {"hookEventName": event, "additionalContext": text}}


def status_for(event, data):
    """The status an event leads to, or None when the event changes nothing."""
    if event in ("UserPromptSubmit", "PostToolUse", "PostToolUseFailure"):
        return "working"
    if event == "PermissionRequest":
        return "needs-you"
    if event == "Notification":
        kind = data.get("notification_type")
        if kind in ASKING:
            return "needs-you"
        # Claude Code waited 60 s for a prompt. Also catches turns ended with Esc, which don't fire Stop.
        return "waiting" if kind == "idle_prompt" else None
    if event in ("Stop", "StopFailure", "Interrupt"):  # Interrupt: Codex, when you stop a turn
        return "waiting"
    return None


def link_terminal_program(agent, project, session):
    """For a Codex session whose hooks run in the background app-server: the Codex program running in a
    terminal for the same project. Prefers one no other session uses; else takes over the newest one
    (a new or resumed conversation in the same window) and removes that older session's file."""
    if agent != "codex":
        return None
    programs = [p for p in agentprocs.codex_terminals() if p["project"] == project]
    if not programs:
        return None
    claimed = {}
    for f in SESSIONS.glob("*.json"):
        rec = read_json(f)
        if rec and rec.get("agent") == "codex" and rec.get("session") != session:
            claimed[rec.get("pid")] = f
    free = [p for p in programs if p["pid"] not in claimed]
    chosen = free[0] if free else programs[0]
    if chosen["pid"] in claimed:
        claimed[chosen["pid"]].unlink(missing_ok=True)
    return chosen


project_root = agentprocs.project_root


def write_json(path, value):
    """Write atomically: other readers never see a half-written file."""
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(value, indent=2) + "\n")
    os.replace(tmp, path)


def read_json(path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def ps(pid, field):
    out = subprocess.run(["ps", "-o", f"{field}=", "-p", str(pid)], capture_output=True, text=True, timeout=2)
    return out.stdout.strip()


def agent_process():
    """The agent's own process: walk up from this hook (hook -> shell -> agent) until a claude/codex/copilot process."""
    pid = os.getppid()
    for _ in range(6):
        if pid <= 1:
            break
        name = os.path.basename(ps(pid, "comm")).lower()
        if any(a in name for a in AGENT_NAMES):
            return pid
        try:
            pid = int(ps(pid, "ppid") or 0)
        except ValueError:
            break
    return os.getppid()  # best guess: the process that ran the hook


def terminal_info(pid):
    """Where the agent runs, so the Focus button can find it later."""
    tty = ps(pid, "tty")
    env = os.environ
    return {
        "app": env.get("TERM_PROGRAM"),  # iTerm.app, Apple_Terminal, vscode, tmux, ...
        "bundle_id": env.get("__CFBundleIdentifier"),  # the macOS app the terminal belongs to
        "tty": f"/dev/{tty}" if tty and tty not in ("?", "??") else None,
        "iterm_session": env.get("ITERM_SESSION_ID"),
        "tmux": env.get("TMUX"),
        "tmux_pane": env.get("TMUX_PANE"),
    }


def ensure_helper():
    """Start the overview helper (../overview/server.py) in the background unless it already answers."""
    import http.client

    port = int(names.env("PORT") or 47800)
    try:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=0.5)
        conn.request("GET", "/api/health", headers={"Host": f"127.0.0.1:{port}"})
        if json.loads(conn.getresponse().read()).get("app") in names.APPS:
            return
    except (OSError, ValueError, http.client.HTTPException):
        pass
    server = Path(__file__).resolve().parent.parent / "overview" / "server.py"
    if not server.is_file():
        return
    STATE.mkdir(parents=True, exist_ok=True)
    with open(STATE / "helper.log", "ab") as log:
        subprocess.Popen([sys.executable, str(server)], stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                         start_new_session=True, close_fds=True)


def start_update_check():
    """Check for a newer Agentcrowsnest in the background (update_check.py), when the last check is old enough."""
    import update_check

    if update_check.due():
        subprocess.Popen([sys.executable, str(Path(__file__).resolve().parent / "update_check.py"), "--if-due"],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True, close_fds=True)


def plans_command():
    """How to run the plans command, as the agent should type it: through ~/.local/bin/agentcrowsnest (what the
    installer links), else the command next to this file."""
    home = str(Path.home())
    if os.path.exists(os.path.join(home, ".local", "bin", "agentcrowsnest")):
        return "~/.local/bin/agentcrowsnest plans"
    path = str(Path(__file__).resolve().parent.parent / "bin" / "agentcrowsnest")
    if path.startswith(home + os.sep) and " " not in path[len(home):]:
        return "~" + path[len(home):] + " plans"
    return ('"' + path + '"' if " " in path else path) + " plans"


def plan_line(project):
    """Where the project's plans stand, for the start of a session; None when there's nothing to say
    (no plan in progress, no open decisions, no things to know, no open bugs)."""
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "plans"))
    import store
    with store.Store() as db:
        found = db.project(project, create=False)
        if found is None:
            return None
        summary = db.summary(found)
        decisions = len(db.decisions(found))
        notes = len(db.notes(found))
        open_bugs = db.bugs(found) if hasattr(db, "bugs") else []
        bugs = len(open_bugs)
        new_bugs = sum(1 for b in open_bugs if b.get("new"))
    lines = []
    if summary:
        text = f"Plan in progress in this project: \"{summary['title']}\" [{summary['plan']}]"
        if summary["steps"] is None:
            text += " (its steps aren't planned yet)."
        else:
            text += f", {summary['done']} of {summary['steps']} steps done"
            step = summary["step"]
            if step:
                text += f"; step {step['position']} \"{step['title']}\" is {'next' if summary['step_is_next'] else 'in progress'}."
            else:
                text += "; all steps are done (finish the plan when the work is merged)."
        lines.append(text)
    counts = [f"{n} {word}" for n, word in ((decisions, "open decision" + ("s" if decisions != 1 else "")),
                                            (notes, "thing" + ("s" if notes != 1 else "") + " to know"),
                                            (bugs, "open bug" + ("s" if bugs != 1 else ""))) if n]
    if counts:
        lines.append(f"Also in this project: {', '.join(counts[:-1]) + ' and ' + counts[-1] if len(counts) > 1 else counts[0]}"
                     f" (plans decisions / notes / bugs).")
    if new_bugs:
        lines.append(f"{new_bugs} of the bugs {'were' if new_bugs != 1 else 'was'} reported by the user on the plan page and "
                     f"{'are' if new_bugs != 1 else 'is'} not organized yet: tidy {'them' if new_bugs != 1 else 'it'} up "
                     f"(see the rules on bugs; plans bugs --new). Do it at the next good moment, not in the middle of other work.")
    if not lines:
        return None
    cmd = plans_command()
    lines.append(f"Details: {cmd} (run it in the project; --help lists every command). Keep the steps up to date with "
                 f"it as you work. Don't start on the plan unless the user asks.")
    return "\n".join(lines)


def new_bugs_note(project, record):
    """Once per bug and session: bugs the user reported on the plan page that nobody has organized yet (the
    helper's quick run may still be at it, or couldn't run). Remembers the told numbers in the session record."""
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "plans"))
    import store
    with store.Store() as db:
        found = db.project(project, create=False)
        if found is None:
            return None
        new = [b for b in db.bugs(found) if b.get("new")]
    told = set(record.get("told_bugs") or [])
    fresh = [b for b in new if b["number"] not in told]
    if not fresh:
        return None
    record["told_bugs"] = sorted(told | {b["number"] for b in fresh})[-50:]
    names_ = ", ".join(f"#{b['number']} \"{b['title']}\"" for b in fresh)
    return (f"The user reported {'a bug' if len(fresh) == 1 else 'bugs'} on the plan page: {names_}. After you've "
            f"answered this message, organize {'it' if len(fresh) == 1 else 'them'} if still marked new (the rules on bugs; "
            f"{plans_command()} bugs --new). Don't interrupt other work for it.")


def discuss_note(project, agent, session, record):
    """The Discuss note for this prompt, if the user clicked Discuss for this session (or for a newly started agent
    of this kind) in the last minutes: (text for the agent, short line shown to the user), or None. Taking it
    removes it, so it is used once."""
    import hashlib

    path = STATE / "discuss" / (hashlib.sha1(project.encode()).hexdigest()[:10] + ".json")  # server.project_id
    note = read_json(path)
    if not isinstance(note, dict) or note.get("project") != project:
        return None
    meant = note.get("session")
    if meant and meant != session:
        # "proc-<pid>": a Codex program that hadn't reported its session yet when the user clicked (it reports with
        # its first prompt, under its own id), so the next Codex prompt in this project takes it.
        if not (str(meant).startswith("proc-") and agent == "codex"):
            return None
    if not meant and note.get("agent") not in (None, agent):
        return None  # Start Codex was clicked, but this is a Claude session
    taken = path.with_name(f".{path.name}.{os.getpid()}.taken")
    try:
        os.replace(path, taken)  # only one prompt gets it
    except OSError:
        return None
    taken.unlink(missing_ok=True)
    if note.get("expires", 0) < time.time():
        return None
    item = note.get("item")
    if isinstance(item, dict) and item.get("kind") == "github":
        return ("The user clicked Connect on the Bugs tab of the plan page: they want this project on GitHub or GitLab, so "
                "its bugs can sync with issues there (the Sync button needs a git remote named origin on github.com or a "
                "GitLab, and GitHub CLI gh or GitLab CLI glab signed in; Bitbucket has no issues any more). Ask them which "
                "platform and how: a new repository (private or public, under which account) or an existing one. Check "
                "whether gh / glab is installed and signed in (gh auth status / glab auth status). Don't create a "
                "repository, add a remote or push anything until the user has said yes to exactly that.",
                "Discussing: connecting this project to GitHub")
    if isinstance(item, dict) and item.get("kind") in ("decision", "note", "bug"):
        kind = item["kind"]
        word = {"decision": "the open decision", "note": "the thing to know", "bug": "the bug"}[kind]
        what = f"{word} #{item.get('number')} \"{item.get('title')}\""
        listing = {"decision": "decisions", "note": "notes", "bug": "bugs"}[kind]
        after = (f" If it gets settled, record it with {plans_command()} decide {item.get('number')} \"…\"." if kind == "decision"
                 else f" Before working on it, ask the user its open questions that have no answer yet (shown by "
                      f"{plans_command()} bugs). When it is fixed, record it with {plans_command()} fix-bug {item.get('number')} \"…\"."
                 if kind == "bug" else "")
        return (f"The user clicked Discuss on the plan page: this message is about {what}. For its details run "
                f"{plans_command()} {listing}. Answer about that; don't start working on it unless the user asks.{after}",
                f"Discussing {what[4:]}")
    what = (f"step {note['step']} \"{note.get('step_title')}\" of the plan \"{note.get('plan_title')}\" [{note['plan']}]"
            if note.get("step") is not None else f"the plan \"{note.get('plan_title')}\" [{note['plan']}]")
    return (f"The user clicked Discuss on the plan page: this message is about {what}. For its details run "
            f"{plans_command()} show {note['plan']}. Answer about that; don't start working on it unless the user asks.",
            f"Discussing {what}")


def ssh_tunnel_notice():
    """SSH hint for the agent: how to open the overview from the laptop when running over SSH."""
    if not (os.environ.get("SSH_CONNECTION") or os.environ.get("SSH_TTY")):
        return None
    import socket
    port = int(names.env("PORT") or 47800)
    local_port = port + 10
    hostname = socket.gethostname()
    return (f"This session runs on a remote server over SSH. "
            f"To open the Agentcrowsnest overview on the laptop: "
            f"`ssh -N -L {local_port}:127.0.0.1:{port} {hostname}` then open http://localhost:{local_port}/ "
            f"(or on the laptop: `agentcrowsnest connect {hostname}`). "
            f"Mention this once to the user if they haven't set up the tunnel yet.")


def update_notice():
    """One line for the agent when the last update check found a newer Agentcrowsnest, once per update."""
    import update_check

    result = update_check.read_result() or {}
    if result.get("status") != "available":
        return None
    key = f"{result.get('head') or result.get('new_version')}+{result.get('behind')}"
    seen = STATE / "update-mentioned"
    try:
        if seen.read_text().strip() == key:
            return None
    except OSError:
        pass
    seen.write_text(key + "\n")
    n = result.get("changes") or result.get("behind") or 0
    titles = "; ".join((result.get("commits") or [])[:5])
    return (f"Agentcrowsnest (the user's agent overview and settings) has an update{' to version ' + result['new_version'] if result.get('new_version') else ''}: {n} new change{'s' if n != 1 else ''} on GitHub"
            f"{' (' + titles + ')' if titles else ''}. Tell the user in one short line at a good moment (don't interrupt "
            f"their task): they can install it with the Update button on the Agentcrowsnest overview (http://localhost:47800), "
            + (f"or with: {plans_command().rsplit(' ', 1)[0]} update." if result.get("kind") == "release"
               else f"or with git pull in {update_check.REPO}."))


def register_project(project, agent, terminal=None):
    STATE.mkdir(parents=True, exist_ok=True)
    with open(STATE / ".projects.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        data = read_json(PROJECTS) or {}
        projects = data.setdefault("projects", {})
        entry = projects.setdefault(project, {"name": os.path.basename(project), "added": now()})
        # every agent used here (each gets a Start button); older entries only know the last one
        used = entry.setdefault("agents", [entry["agent"]] if entry.get("agent") else [])
        entry["agent"] = agent  # the last one: its Start button comes first on the overview
        if agent not in used:
            used.append(agent)
        entry["last_seen"] = now()
        app = (terminal or {}).get("app")
        if app in ("iTerm.app", "Apple_Terminal"):
            entry["terminal"] = app  # the Start button on the overview opens this one again
        write_json(PROJECTS, data)


def main():
    if names.env("HEADLESS") == "1":
        return  # a background run of the helper (it organizes a reported bug): not a session for the overview
    agent = sys.argv[1] if len(sys.argv) > 1 else "claude"
    data = json.load(sys.stdin)
    # Copilot CLI sends Claude Code's fields for events named like Claude's, but its own (camelCase) for
    # permissionRequest: {"hookName": "permissionRequest", "sessionId", "toolName", ...}.
    event = data.get("hook_event_name") or COPILOT_EVENTS.get(data.get("hookName") or "", "")
    session = str(data.get("session_id") or data.get("sessionId") or "")
    if not session or "/" in session or session.startswith("."):
        return
    project = os.environ.get("CLAUDE_PROJECT_DIR") or project_root(os.path.realpath(data.get("cwd") or os.getcwd()))
    project = os.path.realpath(project)
    if project in (os.path.realpath(str(Path.home())), "/"):
        return  # not a project (same rule as the ai-exchange hook)

    SESSIONS.mkdir(parents=True, exist_ok=True)
    path = SESSIONS / f"{session}.json"

    if event == "SessionEnd":
        path.unlink(missing_ok=True)
        return

    record = read_json(path)
    if event == "SessionStart" or record is None:
        # Also when the first event isn't SessionStart: a session that was already running when the hooks were installed.
        pid = agent_process()
        terminal = terminal_info(pid)
        started = None
        if not terminal["tty"]:
            # The hook doesn't run under a terminal: Codex's shared background app-server. Use Codex's program
            # in the terminal for this project instead (right tty and tab for Focus; it ends when you quit).
            linked = link_terminal_program(agent, project, session)
            if linked:
                pid, terminal, started = linked["pid"], linked["terminal"], linked["started"]
        register_project(project, agent, terminal)
        old = record or {}
        record = {
            "agent": agent,
            "session": session,
            "project": project,
            # After an auto-compact the session carries on, so keep its status.
            "status": old.get("status", "waiting") if data.get("source") == "compact" else "waiting",
            "since": old.get("since", now()) if data.get("source") == "compact" else now(),
            "started": old.get("started") or started or now(),  # fixed order of sessions on the overview
            "pid": pid,
            "terminal": terminal,
        }

    elif agent == "codex" and not (record.get("terminal") or {}).get("tty"):
        # Recorded before Codex's terminal program could be found: try again.
        linked = link_terminal_program(agent, project, session)
        if linked:
            record["pid"], record["terminal"] = linked["pid"], linked["terminal"]

    if event == "SessionStart":
        try:
            ensure_helper()
        except Exception:
            pass
        try:
            start_update_check()
        except Exception:
            pass
        notices = []
        for make in (lambda: plan_line(project), update_notice, ssh_tunnel_notice):
            try:
                notice = make()
                if notice:
                    notices.append(notice)
            except Exception:
                pass
        if notices:
            out = context_output(agent, "SessionStart", "\n\n".join(notices))
            try:
                # The note above goes only to the agent; this line is shown to the user (Claude Code when the
                # session opens, Codex with the first prompt).
                sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "plans"))
                import status_line
                shown = status_line.user_line(project)
                if shown and agent != "copilot":  # Copilot doesn't show it
                    out["systemMessage"] = shown
            except Exception:
                pass
            print(json.dumps(out))

    if event == "UserPromptSubmit":
        try:
            note, shown = discuss_note(project, agent, session, record) or (None, None)
            fresh = new_bugs_note(project, record)
            if fresh:
                note = f"{note}\n\n{fresh}" if note else fresh
            if note:
                out = context_output(agent, "UserPromptSubmit", note)
                if shown and agent != "copilot":  # shown to the user: the agent got the Discuss item
                    out["systemMessage"] = shown
                print(json.dumps(out))
        except Exception:
            pass

    status = status_for(event, data)
    if status and status != record.get("status"):
        record["status"] = status
        record["since"] = now()
    if status == "working":
        record.pop("last_message", None)
    elif event in ("Stop", "StopFailure") and isinstance(data.get("last_assistant_message"), str):
        # The end of the agent's reply (often a question to you), for the notification on the overview.
        text = " ".join(data["last_assistant_message"].split())
        record["last_message"] = text if len(text) <= 200 else "…" + text[-199:]
    if event in ("SessionStart", "UserPromptSubmit"):
        record["turn"] = now()
    if agent == "claude" and isinstance(data.get("transcript_path"), str):
        record["transcript"] = data["transcript_path"]  # says when you stopped a turn (overview/interrupted.py)
    record["last_event"] = event
    record["updated"] = now()
    write_json(path, record)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass  # never disturb the agent
    sys.exit(0)

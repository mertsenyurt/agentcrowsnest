# SPDX-FileCopyrightText: 2026 Mert Şenyurt
# SPDX-License-Identifier: Apache-2.0
"""Focus: bring an agent session's terminal tab to the front (macOS).

Used by server.py for POST /api/focus. The session's status file (written by hooks/agent-status.py)
says where the agent runs: terminal app, tty, iTerm2 session id, tmux pane.

    iTerm2        exact session (split pane), found by its unique id, else by tty
    Terminal.app  exact tab, found by tty
    tmux          the agent's pane is selected, then the terminal tab of the attached tmux client is raised
    VS Code etc.  the editor window with the project open (not the terminal panel)
    anything else the app is brought forward (the tab can't be picked)

type_text() types a few words into the session's prompt without pressing Enter (Discuss): iTerm2 and tmux only.

Safety: the AppleScripts below are fixed text. Values from the status file are passed as arguments
(`on run argv`), never pasted into script text.
"""
import os
import shutil
import subprocess
import sys

ITERM = """
on run argv
  set wantId to item 1 of argv
  set wantTty to item 2 of argv
  if application "iTerm2" is not running then return "not-running"
  tell application "iTerm2"
    repeat with w in windows
      repeat with t in tabs of w
        repeat with s in sessions of t
          if (wantId is not "" and unique id of s is wantId) or (wantTty is not "" and tty of s is wantTty) then
            tell w to select
            tell t to select
            tell s to select
            activate
            return "ok"
          end if
        end repeat
      end repeat
    end repeat
  end tell
  return "not-found"
end run
"""

TERMINAL = """
on run argv
  set wantTty to item 1 of argv
  if application "Terminal" is not running then return "not-running"
  tell application "Terminal"
    repeat with w in windows
      repeat with t in tabs of w
        if tty of t is wantTty then
          set selected tab of w to t
          set index of w to 1
          activate
          return "ok"
        end if
      end repeat
    end repeat
  end tell
  return "not-found"
end run
"""

ITERM_TYPE = """
on run argv
  set wantId to item 1 of argv
  set wantTty to item 2 of argv
  set theText to item 3 of argv
  if application "iTerm2" is not running then return "not-running"
  tell application "iTerm2"
    repeat with w in windows
      repeat with t in tabs of w
        repeat with s in sessions of t
          if (wantId is not "" and unique id of s is wantId) or (wantTty is not "" and tty of s is wantTty) then
            tell s to write text theText newline no
            return "ok"
          end if
        end repeat
      end repeat
    end repeat
  end tell
  return "not-found"
end run
"""

APP_NAMES = {
    "iTerm.app": "iTerm2", "Apple_Terminal": "Terminal", "vscode": "the editor",
    "ghostty": "Ghostty", "WarpTerminal": "Warp", "WezTerm": "WezTerm", "tmux": "tmux",
}
EDITORS = {"vscode"}  # TERM_PROGRAM of VS Code and its forks (Cursor, Windsurf, ...)


class FocusError(Exception):
    """A failure the page shows to the person, in plain words."""


def kind(terminal):
    """How well Focus can work for this terminal: 'tab', 'window' or 'app' (or None: not at all)."""
    t = terminal or {}
    app = t.get("app")
    if sys.platform != "darwin":  # Linux: only tmux can be brought forward (for now); the page then shows no button
        return "tab" if t.get("tmux_pane") else None
    if t.get("tmux_pane") or app in ("iTerm.app", "Apple_Terminal") or t.get("iterm_session"):
        return "tab"
    if app in EDITORS:
        return "window"
    if t.get("bundle_id"):
        return "app"
    if t.get("tty"):
        return "tab"  # app unknown: look for the tty in iTerm2 and Terminal.app
    return None


def osascript(script, *args, timeout=8):
    try:
        out = subprocess.run(["osascript", "-e", script, *args], capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError:
        raise FocusError("This works on macOS only.")
    except subprocess.TimeoutExpired:
        raise FocusError("The terminal didn't answer in time.")
    if out.returncode != 0:
        if "-1743" in out.stderr or "Not authorized" in out.stderr:
            raise FocusError("macOS blocked it. Allow it under System Settings → Privacy & Security → Automation.")
        raise FocusError("The terminal couldn't be controlled: " + out.stderr.strip()[:120])
    return out.stdout.strip()


def raise_iterm(session_id, tty):
    return osascript(ITERM, session_id or "", tty or "")


def raise_terminal_app(tty):
    return osascript(TERMINAL, tty or "")


def raise_by_tty(tty):
    """Find the tab with this tty in iTerm2 or Terminal.app (used for the terminal a tmux client runs in)."""
    for fn in (lambda: raise_iterm("", tty), lambda: raise_terminal_app(tty)):
        if fn() == "ok":
            return True
    return False


def tmux(socket, *args):
    exe = shutil.which("tmux") or next((p for p in ("/opt/homebrew/bin/tmux", "/usr/local/bin/tmux") if os.path.exists(p)), None)
    if not exe:
        raise FocusError("tmux wasn't found.")
    cmd = [exe] + (["-S", socket] if socket else []) + list(args)
    out = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
    if out.returncode != 0:
        raise FocusError("tmux: " + (out.stderr.strip() or "failed")[:120])
    return out.stdout.strip()


def focus_tmux(t):
    pane = t["tmux_pane"]
    socket = (t.get("tmux") or "").split(",")[0] or None
    session = tmux(socket, "display-message", "-p", "-t", pane, "#{session_name}")
    tmux(socket, "select-window", "-t", pane)
    tmux(socket, "select-pane", "-t", pane)
    clients = tmux(socket, "list-clients", "-F", "#{client_tty} #{session_name}").splitlines()
    ttys = [c.split(" ", 1)[0] for c in clients if c.split(" ", 1)[-1] == session]
    if not ttys and clients:  # no client shows this tmux session: switch the first client to it
        tty = clients[0].split(" ", 1)[0]
        tmux(socket, "switch-client", "-c", tty, "-t", pane)
        ttys = [tty]
    if not ttys:
        raise FocusError("The tmux session isn't attached in any terminal.")
    if sys.platform == "darwin" and not raise_by_tty(ttys[0]):
        raise FocusError("Selected the tmux pane, but couldn't find its terminal window.")


def type_text(record, text):
    """Type text into the session's prompt without pressing Enter (Discuss: what the next message is about).
    Works in tmux and iTerm2; elsewhere nothing is typed. True when it was typed. Never raises."""
    t = record.get("terminal") or {}
    try:
        if t.get("tmux_pane"):
            socket = (t.get("tmux") or "").split(",")[0] or None
            tmux(socket, "send-keys", "-t", t["tmux_pane"], "-l", "--", text)
            return True
        if sys.platform == "darwin" and (t.get("app") == "iTerm.app" or t.get("iterm_session")):
            uid = (t.get("iterm_session") or "").split(":", 1)[-1]
            return osascript(ITERM_TYPE, uid, t.get("tty") or "", text) == "ok"
    except Exception:
        pass
    return False


def focus(record):
    """Bring the session's terminal forward. Returns a short note for the page, or raises FocusError."""
    t = record.get("terminal") or {}
    app = t.get("app")
    k = kind(t)
    if k is None:
        raise FocusError("This terminal can't be brought forward.")
    if t.get("tmux_pane"):
        focus_tmux(t)
        return ""
    if sys.platform != "darwin":
        raise FocusError("On Linux, the Terminal button works for sessions in tmux only (for now). Switch to the terminal yourself.")
    if app == "iTerm.app" or t.get("iterm_session"):
        uid = (t.get("iterm_session") or "").split(":", 1)[-1]
        result = raise_iterm(uid, t.get("tty"))
    elif app == "Apple_Terminal":
        result = raise_terminal_app(t.get("tty"))
    elif not t.get("bundle_id") and t.get("tty"):
        if raise_by_tty(t["tty"]):
            return ""
        raise FocusError("The tab wasn't found in iTerm2 or Terminal. Was it closed?")
    else:
        # Editors (window with the project) and other terminals (just the app): open -b <bundle id> [project]
        args = ["open", "-b", t["bundle_id"]] + ([record["project"]] if k == "window" and record.get("project") else [])
        if subprocess.run(args, capture_output=True, timeout=8).returncode != 0:
            raise FocusError("The app couldn't be opened.")
        return "" if k == "window" else f"Brought {APP_NAMES.get(app, app or 'the app')} forward; it can't pick the tab."
    if result == "not-running":
        raise FocusError(f"{APP_NAMES.get(app, 'The terminal')} isn't running.")
    if result != "ok":
        raise FocusError("The tab wasn't found. Was it closed?")
    return ""

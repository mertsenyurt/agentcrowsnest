# SPDX-FileCopyrightText: 2026 Mert Şenyurt
# SPDX-License-Identifier: Apache-2.0
"""Start: open a new terminal in a project and start an agent there (macOS).

Used by server.py for POST /api/start. The terminal is the one the project's agent last ran in
(projects.json, written by hooks/agent-status.py), else iTerm2 when it's installed, else Terminal.app.

    iTerm2        a new tab in the front window (or the first window, if iTerm2 wasn't running)
    Terminal.app  a new window

The new shell gets `cd '<project>' && claude` (or codex). Safety: the agent is one of a fixed list; the
project path comes from projects.json and is shell-quoted; the AppleScripts are fixed text and get the
command as an argument (`on run argv`), never pasted into script text.
"""
import os
import shlex
import sys

from focus import FocusError, osascript

AGENTS = {"claude": "claude", "codex": "codex", "copilot": "copilot"}  # agent -> command typed into the new terminal
ITERM_APP = "/Applications/iTerm.app"

ITERM = """
on run argv
  set cmd to item 1 of argv
  set wasRunning to application "iTerm2" is running
  tell application "iTerm2"
    activate
    if not wasRunning then
      repeat 50 times
        if (count of windows) > 0 then exit repeat
        delay 0.1
      end repeat
    end if
    if (count of windows) = 0 then
      create window with default profile
    else if wasRunning then
      tell current window to create tab with default profile
    end if
    tell current session of current window to write text cmd
  end tell
  return "ok"
end run
"""

TERMINAL = """
on run argv
  set cmd to item 1 of argv
  tell application "Terminal"
    -- launch (not activate) starts Terminal without its own empty window; do script opens the new window
    launch
    do script cmd
    activate
  end tell
  return "ok"
end run
"""


def terminal_for(info):
    """'iTerm.app' or 'Apple_Terminal': where Start opens the new terminal."""
    remembered = (info or {}).get("terminal")
    if remembered in ("iTerm.app", "Apple_Terminal"):
        return remembered
    return "iTerm.app" if os.path.isdir(ITERM_APP) else "Apple_Terminal"


def start(project, agent, info=None):
    """Open a terminal in the project folder and start the agent. Returns the terminal's name, or raises FocusError."""
    if agent not in AGENTS:
        raise FocusError("Unknown agent.")
    if not os.path.isdir(project):
        raise FocusError("The project folder isn't there anymore.")
    cmd = f"cd {shlex.quote(project)} && {AGENTS[agent]}"
    if sys.platform != "darwin":
        raise FocusError(f"Start opens a terminal on macOS only (for now). In a terminal, run: {cmd}")
    term = terminal_for(info)
    script, name = (ITERM, "iTerm2") if term == "iTerm.app" else (TERMINAL, "Terminal")
    if osascript(script, cmd, timeout=20) != "ok":  # a cold start of the app can take a while
        raise FocusError(f"{name} couldn't open a new tab.")
    return name

# SPDX-FileCopyrightText: 2026 Mert Şenyurt
# SPDX-License-Identifier: Apache-2.0
"""Find agent programs running in terminals (ps, plus lsof on macOS or /proc on Linux), for agent-status.py and the
overview helper.

Why: Codex CLI (0.169+) runs its hooks from a shared background "app-server" process, not from the
program in your terminal, and it fires SessionStart only with the first prompt. So for Codex we look
for the terminal program itself: it shows the session as soon as Codex opens, and it tells which
terminal tab (tty, iTerm2 session, tmux pane) the session belongs to.
"""
import os
import re
import subprocess
import sys
import time
from pathlib import Path

_cache = {}  # (pid, start) -> details that don't change while the process runs (cwd, environment)
ENV_KEYS = ("TERM_PROGRAM", "__CFBundleIdentifier", "ITERM_SESSION_ID", "TMUX", "TMUX_PANE")


def project_root(cwd):
    """The project folder for a session started in cwd: the nearest folder (cwd or above) holding
    ai-exchange/, else the nearest holding .git, else cwd itself (never the home folder or /)."""
    path = Path(cwd)
    for marker in ("ai-exchange", ".git"):
        for p in [path, *path.parents]:
            if p == Path.home() or p == Path("/"):
                break
            if (p / marker).exists():
                return os.path.realpath(p)
    return os.path.realpath(path)


def _run(*cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=3).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def _seconds(etime):
    """ps etime ([[dd-]hh:]mm:ss) in seconds."""
    days, _, rest = etime.strip().rpartition("-")
    parts = [int(x) for x in rest.split(":")]
    while len(parts) < 3:
        parts.insert(0, 0)
    return (int(days) if days else 0) * 86400 + parts[0] * 3600 + parts[1] * 60 + parts[2]


def _details(pid):
    if sys.platform.startswith("linux"):
        return _details_linux(pid)
    cwd = next((l[1:] for l in _run("lsof", "-a", "-p", str(pid), "-d", "cwd", "-Fn").splitlines() if l.startswith("n")), None)
    env_text = _run("ps", "-E", "-ww", "-o", "command=", "-p", str(pid))
    env = {}
    for key in ENV_KEYS:
        m = re.search(r"(?:^|\s)" + re.escape(key) + r"=(\S*)", env_text)
        env[key] = m.group(1) if m else None
    return cwd, env


def _details_linux(pid):
    """The same from /proc: the program's folder and the environment it started with (readable for our own programs)."""
    try:
        cwd = os.readlink(f"/proc/{pid}/cwd")
    except OSError:
        cwd = None
    env = dict.fromkeys(ENV_KEYS)
    try:
        with open(f"/proc/{pid}/environ", "rb") as f:
            for item in f.read().split(b"\0"):
                key, _, value = item.decode(errors="replace").partition("=")
                if key in env:
                    env[key] = value
    except OSError:
        pass
    return cwd, env


def codex_terminals():
    """Codex programs running in a terminal (not its background app-server), newest first."""
    found = []
    every = ["-e"] if sys.platform.startswith("linux") else ["-ax"]
    for line in _run("ps", *every, "-o", "pid=,tty=,etime=,comm=").splitlines():
        parts = line.split(None, 3)
        if len(parts) < 4 or os.path.basename(parts[3]) != "codex" or parts[1] in ("?", "??"):
            continue
        pid, tty, age = int(parts[0]), parts[1], _seconds(parts[2])
        start = int(time.time() - age)
        key = (pid, start // 5)  # a reused pid gets a new start time
        if key not in _cache:
            _cache[key] = _details(pid)
        cwd, env = _cache[key]
        if not cwd:
            continue
        found.append({
            "pid": pid,
            "project": project_root(cwd),
            "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(start)),
            "terminal": {
                "app": env["TERM_PROGRAM"], "bundle_id": env["__CFBundleIdentifier"], "tty": f"/dev/{tty}",
                "iterm_session": env["ITERM_SESSION_ID"], "tmux": env["TMUX"], "tmux_pane": env["TMUX_PANE"],
            },
        })
    return sorted(found, key=lambda p: p["started"], reverse=True)

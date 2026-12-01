# SPDX-FileCopyrightText: 2026 Mert Şenyurt
# SPDX-License-Identifier: Apache-2.0
"""Organize a bug the user just reported on the plan page, right away: a short Claude Code run in the background.

The run gets the bug (the user's words, its screenshots' paths) and answers with JSON only: a clear title, a
detail with the same meaning (typos fixed, the user's language) and open questions for what's missing. It may
read only that bug's screenshots and can't run commands or change files; this module writes the answer into the
plans database (organize_bug, ask_bug). Haiku keeps it quick and cheap.

Without Claude Code, or if the run fails, the bug stays "new": the next agent session (and any running session,
with the user's next message) is told to organize it, as before. AGENTCROWSNEST_TIDY_BUGS=off turns this off.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "hooks"))
import names  # noqa: E402

TIMEOUT = 180
_busy = set()          # (project folder, bug number) being organized now
_busy_lock = threading.Lock()

PROMPT = """You organize one bug report for a software project. The user typed it quickly on a web page, so it may
have typos and be unclear. Answer with JSON only, no other text:

{{"title": "...", "detail": "...", "questions": ["...", "..."]}}

- title: a clear, short title (under 80 characters) saying what is wrong.
- detail: what happens, where, and what the user expected, in full sentences. Keep the meaning exactly; don't add
  facts, causes or fixes. Fix typos and grammar. Use the user's language.
- questions: what a developer would need to know to understand or reproduce it that the report doesn't say
  (for example the version, device or browser, the steps, what was expected). At most 4, short, in the user's
  language. An empty list if nothing is missing. Don't ask what the report or the screenshots already answer.
{screens}
The bug report, as the user wrote it:
<<<
{text}
>>>"""


def enabled():
    return (names.env("TIDY_BUGS") or "on").lower() not in ("off", "0", "no", "false")


def claude_path():
    found = shutil.which("claude")
    if found:
        return found
    for path in (Path.home() / ".local/bin/claude", Path.home() / ".claude/local/claude",
                 Path("/opt/homebrew/bin/claude"), Path("/usr/local/bin/claude")):
        if os.access(path, os.X_OK):
            return str(path)
    return None


def busy(folder):
    """Numbers of the project's bugs being organized right now."""
    with _busy_lock:
        return sorted(n for f, n in _busy if f == folder)


def start(folder, bug, store_module):
    """Organize the bug in the background (bug: the dict add_bug returned). Returns whether a run started."""
    claude = claude_path()
    if not enabled() or not claude:
        return False
    key = (folder, bug["number"])
    with _busy_lock:
        if key in _busy:
            return False
        _busy.add(key)
    threading.Thread(target=_run, args=(claude, folder, bug, store_module), daemon=True).start()
    return True


def _answer(text):
    """The JSON object in the run's answer, or None."""
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        return None
    try:
        data = json.loads(m.group(0))
    except ValueError:
        return None
    if not isinstance(data, dict) or not isinstance(data.get("title"), str) or not data["title"].strip():
        return None
    return data


def _run(claude, folder, bug, store_module):
    try:
        files = [f for f in bug.get("files") or [] if os.path.isfile(os.path.join(folder, f))]
        screens = ("\nScreenshots the user added (read them with the Read tool; they may answer some questions):\n" +
                   "\n".join(f"- {f}" for f in files) + "\n") if files else ""
        prompt = PROMPT.format(text=bug.get("reported") or bug.get("title") or "", screens=screens)
        allowed = [f"Read(./{f})" for f in files]
        args = [claude, "-p", prompt, "--model", names.env("TIDY_MODEL") or "haiku", "--output-format", "json",
                "--no-session-persistence", "--disallowedTools", "Bash,Edit,Write,NotebookEdit,WebFetch,WebSearch,Task"]
        if allowed:
            args += ["--allowedTools", ",".join(allowed)]
        env = {**os.environ, "AGENTCROWSNEST_HEADLESS": "1"}  # our hooks leave this run off the overview
        done = subprocess.run(args, cwd=folder, capture_output=True, text=True, timeout=TIMEOUT, env=env,
                              stdin=subprocess.DEVNULL)
        result = done.stdout
        try:
            result = json.loads(done.stdout).get("result") or ""
        except (ValueError, AttributeError):
            pass
        data = _answer(result)
        if done.returncode != 0 or data is None:
            return  # stays new: an agent session organizes it later
        questions = [q.strip() for q in data.get("questions") or [] if isinstance(q, str) and q.strip()][:4]
        detail = data.get("detail") if isinstance(data.get("detail"), str) else None
        with store_module.Store() as db:
            project = db.project(folder)
            current = next((b for b in db.bugs(project) if b["number"] == bug["number"]), None)
            if current is None or not current.get("new"):
                return  # fixed, or an agent organized it meanwhile
            db.organize_bug(project, bug["number"], data["title"].strip()[:120], (detail or "").strip()[:5000] or None)
            for q in questions:
                db.ask_bug(project, bug["number"], q[:300])
    except Exception:
        pass  # stays new
    finally:
        with _busy_lock:
            _busy.discard((folder, bug["number"]))

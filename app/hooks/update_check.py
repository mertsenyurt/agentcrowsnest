#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Mert Şenyurt
# SPDX-License-Identifier: Apache-2.0
"""Update check for Agentcrowsnest: does GitHub have a newer version than this clone?

    python3 update_check.py            # check now (unless another check is running)
    python3 update_check.py --if-due   # only when the last check is older than CHECK_EVERY
    python3 update_check.py --apply    # update now (what the overview's Update button does)

check_now() is what the overview's "Check for updates" button uses: it checks right away, whatever the time of the
last check, and returns the result.

The agent status hook starts it in the background on SessionStart (with --if-due), so it never slows
a session down. The result goes to update.json in the state folder (~/.local/state/agentcrowsnest, or
$AGENTCROWSNEST_STATE); the overview helper and the SessionStart hook read it from there:

    {"checked": "...", "status": "available" | "up-to-date" | "skipped" | "error",
     "reason": "...", "behind": 3, "changes": 2, "commits": ["title", ...], "branch": "main", "remote": "origin/main",
     "version": "1.0.0", "new_version": "1.1.0"}

"version" is this clone's VERSION file, "new_version" the one on GitHub (both missing when there is no VERSION file).

"behind" counts every new commit (it decides whether there is an update); "changes" leaves out merge commits,
like the "commits" titles, and is the number shown to you.

A binary release (RELEASE.json next to app/, no .git) checks GitHub's latest release instead: "commits" are the
lines of its release notes, and apply() runs the release's get.sh for the new version, which downloads and checks
it, tries it, switches ~/.local/share/agentcrowsnest/current to it and keeps the version before. The overview helper
then restarts into the new folder. AGENTCROWSNEST_REPO checks another repository, and AGENTCROWSNEST_RELEASE_URL
reads the release from another address (for testing; file:// works too).

Checking only fetches; it never changes the clone. apply() (the Update button) fast-forwards the clone
(never a merge, never over local changes) and runs install.sh when the update changed it. Both skip (status "skipped") a clone that is on another
branch, has local changes or local commits, so working on Agentcrowsnest itself is never disturbed.
Set AGENTCROWSNEST_UPDATE_CHECK=off to turn the check off.
"""
import calendar
import fcntl
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import names  # noqa: E402  (names.py next to this file)

STATE = names.state_dir()
RESULT = STATE / "update.json"
REPO = Path(__file__).resolve().parent.parent.parent  # app/hooks/update_check.py -> the clone (or a binary release)
CHECK_EVERY = float(names.env("UPDATE_EVERY") or 6 * 3600)  # seconds
MAX_COMMITS = 20


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def git(*args, timeout=10):
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_ASKPASS="true", LC_ALL="C")
    out = subprocess.run(["git", "-C", str(REPO), *args], capture_output=True, text=True, timeout=timeout, env=env)
    if out.returncode != 0:
        lines = (out.stderr or out.stdout).strip().splitlines()
        raise RuntimeError(lines[0].removeprefix("fatal: ") if lines else f"git {args[0]} failed")
    return out.stdout.strip()


def read_version(text):
    text = (text or "").strip()
    return text if text and len(text) <= 20 and all(part.isdigit() for part in text.split(".")) else None


def installed():
    """This clone's version (the VERSION file) and commit, e.g. {"version": "1.0.0", "commit": "a7a5918"}."""
    try:
        version = read_version((REPO / "VERSION").read_text())
    except OSError:
        version = None
    try:
        commit = git("rev-parse", "--short", "HEAD", timeout=5)
    except Exception:
        commit = None
    return {"version": version, "commit": commit}


def remote_version(remote):
    try:
        return read_version(git("show", f"{remote}:VERSION"))
    except RuntimeError:
        return None  # an older version without a VERSION file


def release_info():
    """{"repo", "platform", "version"} for a binary release install, else None (a git clone)."""
    if (REPO / ".git").exists():
        return None
    try:
        info = json.loads((REPO / "RELEASE.json").read_text())
        return info if isinstance(info, dict) and info.get("platform") else None
    except (OSError, ValueError):
        return None


def version_key(text):
    return tuple(int(part) for part in text.split("."))


def note_lines(body):
    """The release notes as short lines: the list items, without "by @someone in <link>" (GitHub's own notes)."""
    lines = []
    for line in (body or "").splitlines():
        line = line.strip()
        if line[:2] in ("* ", "- "):
            line = line[2:].strip()
            if " by @" in line:
                line = line[:line.rindex(" by @")]
            if line:
                lines.append(line)
    return lines[:MAX_COMMITS]


def latest_release(info):
    """GitHub's latest release for the release install: (version, notes, page)."""
    repo = names.env("REPO") or info.get("repo") or "mertsenyurt/agentcrowsnest"
    url = names.env("RELEASE_URL") or f"https://api.github.com/repos/{repo}/releases/latest"
    request = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json", "User-Agent": "agentcrowsnest-update-check"})
    try:
        with urllib.request.urlopen(request, timeout=15) as answer:
            data = json.loads(answer.read().decode())
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise RuntimeError(f"no release found for {repo} on GitHub (or the repository is private)")
        raise RuntimeError(f"GitHub answered {e.code}")
    except urllib.error.URLError as e:
        raise RuntimeError(f"couldn't reach GitHub ({e.reason})")
    version = read_version(str(data.get("tag_name") or "").lstrip("v"))
    if not version:
        raise RuntimeError(f"the latest release has no version tag ({data.get('tag_name')!r})")
    return version, note_lines(data.get("body")), data.get("html_url")


def check_release(info):
    version = installed()["version"] or info.get("version")
    new, notes, page = latest_release(info)
    newer = bool(version) and version_key(new) > version_key(version)
    return write_result({"status": "available" if newer else "up-to-date", "kind": "release", "behind": 1 if newer else 0,
                         "changes": max(len(notes), 1) if newer else 0, "commits": notes if newer else [],
                         "version": version, "new_version": new if newer else None, "page": page})


def apply_release(info):
    """Install the newest release with the installed release's get.sh (it keeps the version before)."""
    result = check_release(info)
    if result["status"] != "available":
        return {**result, "updated": False}
    env = dict(os.environ, AGENTCROWSNEST_VERSION=result["new_version"],
               AGENTCROWSNEST_REPO=names.env("REPO") or info.get("repo") or "")
    run = subprocess.run(["sh", str(REPO / "get.sh")], capture_output=True, text=True, timeout=600,
                         stdin=subprocess.DEVNULL, env=env, cwd=str(REPO))
    output = (run.stdout + run.stderr)[-2000:]
    if run.returncode != 0:
        last = [line for line in output.splitlines() if line.strip()]
        reason = last[-1].removeprefix("Agentcrowsnest: ") if last else "get.sh failed"
        return {"updated": False, "status": "error", "reason": reason[:200], "installer": {"ok": False, "output": output}}
    write_result({"status": "up-to-date", "kind": "release", "behind": 0, "changes": 0, "commits": [],
                  "version": result["new_version"], "updated_from": result["version"]})
    return {"updated": True, "status": "updated", "from_version": result["version"], "version": result["new_version"],
            "behind": 1, "changes": result["changes"], "commits": result["commits"],
            "installer": {"ok": True, "output": output}}


def read_result():
    try:
        return json.loads(RESULT.read_text())
    except (OSError, ValueError):
        return None


def write_result(value):
    STATE.mkdir(parents=True, exist_ok=True)
    value = {"checked": now(), **value}
    tmp = RESULT.with_name(f".update.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(value, indent=2) + "\n")
    os.replace(tmp, RESULT)
    return value


def due():
    last = read_result()
    if not last:
        return True
    try:
        checked = calendar.timegm(time.strptime(last["checked"], "%Y-%m-%dT%H:%M:%SZ"))
    except (KeyError, ValueError, TypeError):
        return True
    return time.time() - checked >= CHECK_EVERY


def tracked_branch():
    """The remote branch updates come from: the upstream of main, else origin's default branch."""
    try:
        return git("rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{upstream}")
    except RuntimeError:
        pass
    try:
        return git("symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    except RuntimeError:
        return "origin/main"


def check():
    """Fetch and compare; returns the result (also written to update.json)."""
    info = release_info()
    if info:
        return check_release(info)
    if not (REPO / ".git").exists():
        return write_result({"status": "skipped", "reason": "not a git clone"})
    branch = git("rev-parse", "--abbrev-ref", "HEAD")
    remote = tracked_branch()
    default = remote.split("/", 1)[1] if "/" in remote else "main"
    if branch != default:
        return write_result({"status": "skipped", "reason": f"on branch {branch}, not {default}", "branch": branch})
    if git("status", "--porcelain", "--untracked-files=no"):
        return write_result({"status": "skipped", "reason": "the clone has local changes", "branch": branch})
    name, _, ref = remote.partition("/")
    git("fetch", "--quiet", name, ref, timeout=30)
    behind = int(git("rev-list", "--count", f"HEAD..{remote}") or 0)
    ahead = int(git("rev-list", "--count", f"{remote}..HEAD") or 0)
    if ahead:
        return write_result({"status": "skipped", "reason": "the clone has local commits", "branch": branch, "remote": remote})
    commits = git("log", f"--max-count={MAX_COMMITS}", "--no-merges", "--format=%s", f"HEAD..{remote}").splitlines() if behind else []
    changes = max(int(git("rev-list", "--count", "--no-merges", f"HEAD..{remote}") or 0), 1) if behind else 0
    return write_result({"status": "available" if behind else "up-to-date", "behind": behind, "changes": changes, "commits": commits,
                         "branch": branch, "remote": remote, "head": git("rev-parse", "--short", "HEAD"),
                         "version": installed()["version"], "new_version": remote_version(remote) if behind else None})


def apply():
    """Update the clone to the remote branch (fast-forward only); returns what happened."""
    STATE.mkdir(parents=True, exist_ok=True)
    with open(STATE / ".update.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)  # waits for a running check
        try:
            info = release_info()
            if info:
                return apply_release(info)
            result = check()  # fetches again, and re-checks branch, local changes and commits
            if result["status"] != "available":
                return {**result, "updated": False}
            remote = result["remote"]
            old = git("rev-parse", "HEAD")
            git("merge", "--ff-only", "--quiet", remote, timeout=30)
            new = git("rev-parse", "HEAD")
            changed = git("diff", "--name-only", old, new).splitlines()
            out = {"updated": True, "status": "updated", "from": old[:7], "to": new[:7],
                   "from_version": result.get("version"), "version": installed()["version"],
                   "behind": result["behind"], "changes": result["changes"], "commits": result["commits"], "installer": None}
            if "install.sh" in changed:
                # New or changed hooks: install.sh adds them (it's safe to run again).
                run = subprocess.run(["bash", str(REPO / "install.sh")], capture_output=True, text=True, timeout=120,
                                     stdin=subprocess.DEVNULL, cwd=str(REPO))
                out["installer"] = {"ok": run.returncode == 0, "output": (run.stdout + run.stderr)[-2000:]}
            write_result({"status": "up-to-date", "behind": 0, "changes": 0, "commits": [], "branch": result["branch"],
                          "remote": remote, "head": new[:7], "updated_from": old[:7], "version": installed()["version"]})
            return out
        except Exception as e:
            return {"updated": False, "status": "error", "reason": str(e)[:200] or type(e).__name__}


def check_now(wait=True):
    """Check right away (not only when due) and return the result, also written to update.json.

    wait=True waits for a check or update that is already running, then checks again;
    wait=False returns None instead when one is running."""
    STATE.mkdir(parents=True, exist_ok=True)
    with open(STATE / ".update.lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX if wait else fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return None  # another check is running
        try:
            return check()
        except Exception as e:  # offline, git missing, timeout...: note it, try again next time
            return write_result({"status": "error", "reason": str(e)[:200] or type(e).__name__})


def main():
    if (names.env("UPDATE_CHECK") or "").lower() in ("off", "0", "no", "false"):
        return
    if "--apply" in sys.argv:
        return print(json.dumps(apply(), indent=2))
    if "--if-due" in sys.argv and not due():
        return
    check_now(wait=False)


if __name__ == "__main__":
    main()

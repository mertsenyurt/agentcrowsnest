# SPDX-FileCopyrightText: 2026 Mert Şenyurt
# SPDX-License-Identifier: Apache-2.0
"""Sync a project's bugs (plans database) with the issues of its repository on GitHub or GitLab.

The platform comes from the project's git remote "origin": github.com is GitHub (through GitHub CLI, gh); a host
with "gitlab" in its name, or the one in GITLAB_HOST, is GitLab (through GitLab CLI, glab; gitlab.com or a
self-hosted GitLab). The rules are the same for both, and nothing is ever deleted on either side:
- an open bug without an issue gets one (label "bug"); its number and address are kept with the bug;
- an open issue labelled "bug" that no bug is linked to becomes a bug, also one made from a teammate's bug: several
  people can sync the same repository, each with their own database. Bug numbers differ between them, so an issue
  carries the bug's unique id too, and only that says whether it was made from one of our bugs;
- closing and reopening go both ways: the side that changed since the last sync wins (each bug keeps both states
  as they were at its last sync). If both changed and disagree, the open side wins, so nothing gets lost;
- an issue that is gone (deleted or moved) leaves its bug as it is; titles and texts aren't overwritten;
- a bug deleted in Agentcrowsnest leaves its issue as it is, and its issue isn't brought back as a bug;
- a bug linked to an issue somewhere else (the project moved from GitHub to GitLab) is left alone;
- screenshots (in the project's ai-exchange/inbox/) are uploaded with the CLI's --attach: with a new issue, and as a
  comment on an existing one for screenshots it doesn't have yet; each one once.

Bitbucket Cloud has no issue tracker any more (shut down on 20 August 2026), so Bitbucket projects can't sync.
AGENTCROWSNEST_GH / AGENTCROWSNEST_GLAB can name other CLIs (tests use fake ones).
"""
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "hooks"))
import names  # noqa: E402

# git@host:owner/repo.git, https://host/group/sub/repo(.git), ssh://git@host[:port]/group/repo.git
REMOTE = re.compile(r"^(?:[a-z+]+://)?(?:[^@/]+@)?([A-Za-z0-9.-]+)(?::\d+)?[:/]+(.+?)(?:\.git)?/?$")
MARK = re.compile(r"_From Agentcrowsnest, bug #\d+(?: \(([0-9a-z]+)\))?\._")  # the last line of an issue a sync made: the
# bug's number (for people) and unique id (issues from before version 1.0.0 of the new repository have none)
_repo_cache = {}   # project folder -> (time, repo info or None)
_locks = {}
_locks_guard = threading.Lock()


class SyncError(Exception):
    """Something the user has to fix (CLI missing or signed out, no access); the message says what."""


class CliFailed(RuntimeError):
    """A CLI exited with an error; .stdout keeps what it printed (an issue's address when only an upload failed)."""
    def __init__(self, text, stdout=""):
        super().__init__(text)
        self.stdout = stdout or ""


def _find(name, env):
    chosen = names.env(env)
    if chosen:
        return chosen
    found = shutil.which(name)
    if found:
        return found
    for folder in ("/opt/homebrew/bin", "/usr/local/bin", "/usr/bin"):  # the helper may run with a short PATH
        if os.access(f"{folder}/{name}", os.X_OK):
            return f"{folder}/{name}"
    return None


def _run(cli, install, args, timeout=60, env=None):
    path = _find(cli, cli.upper())
    hint = f"Install it ({install}) and sign in with {cli} auth login."
    if not path:
        raise SyncError(f"The {cli} command isn't installed. {hint}")
    try:
        done = subprocess.run([path, *args], capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL,
                              env={**os.environ, "GH_PROMPT_DISABLED": "1", "NO_COLOR": "1", "GLAB_NO_PROMPT": "1", **(env or {})})
    except subprocess.TimeoutExpired:
        raise SyncError("The server didn't answer in time. Try again.")
    except OSError:
        raise SyncError(f"The {cli} command couldn't be started. {hint}")
    if done.returncode != 0:
        err = (done.stderr or done.stdout).strip().splitlines()
        text = err[-1] if err else f"{cli} failed ({done.returncode})"
        low = text.lower()
        if "auth login" in low or "not logged" in low or "401" in low or "unauthorized" in low:
            raise SyncError(f"{cli} isn't signed in. Run {cli} auth login in a terminal, then sync again.")
        raise CliFailed(text, done.stdout)
    return done.stdout


def _attach_args(folder, files):
    """--attach for each screenshot that is still there, with its file name as the alt text."""
    args = []
    for f in files:
        path = os.path.join(folder, f)
        if os.path.isfile(path):
            args += ["--attach", f"{path}#{Path(f).name.replace('#', ' ')}"]
    return args


def _unknown_attach(error):
    low = str(error).lower()
    return "attach" in low and ("unknown" in low or "flag" in low)


class GitHub:
    name, cli, install = "GitHub", "gh", "brew install gh"
    no_attach = "GitHub CLI is too old to upload screenshots (it needs --attach, version 2.99 or newer); update it, e.g. brew upgrade gh."

    def __init__(self, host, repo):
        self.host, self.repo, self.url = host, repo, f"https://github.com/{repo}"

    def run(self, args):
        return _run(self.cli, self.install, args)

    def issues(self):
        """All issues: {number: {number, title, body, state: OPEN|CLOSED, url, labels: [names]}}."""
        out = json.loads(self.run(["issue", "list", "-R", self.repo, "--state", "all", "--limit", "1000",
                                   "--json", "number,title,body,state,url,labels"]) or "[]")
        return {i["number"]: dict(i, labels=[str(label.get("name", "")) for label in i.get("labels") or []]) for i in out}

    def create(self, title, body, label, attach):
        return self.run(["issue", "create", "-R", self.repo, "--title", title, "--body", body] +
                        (["--label", label] if label else []) + attach)

    def close(self, number, comment):
        self.run(["issue", "close", str(number), "-R", self.repo, "--comment", comment])

    def reopen(self, number):
        self.run(["issue", "reopen", str(number), "-R", self.repo])

    def comment(self, number, body, attach):
        self.run(["issue", "comment", str(number), "-R", self.repo, "--body", body] + attach)


class GitLab(GitHub):
    name, cli, install = "GitLab", "glab", "brew install glab"
    no_attach = "GitLab CLI is too old to upload screenshots (it needs --attach); update it, e.g. brew upgrade glab."

    def __init__(self, host, repo):
        self.host, self.repo, self.url = host, repo, f"https://{host}/{repo}"
        self.target = repo if host == "gitlab.com" else self.url  # glab takes a full address for a self-hosted GitLab

    def run(self, args):
        return _run(self.cli, self.install, args, env=None if self.host == "gitlab.com" else {"GITLAB_HOST": self.host})

    def issues(self):
        found, page = {}, 1
        while page <= 50:
            out = json.loads(self.run(["issue", "list", "-R", self.target, "--all", "-O", "json", "--per-page", "100",
                                       "--page", str(page)]) or "[]")
            for i in out:
                found[i["iid"]] = {"number": i["iid"], "title": i.get("title") or "", "body": i.get("description") or "",
                                   "state": "OPEN" if i.get("state") == "opened" else "CLOSED", "url": i.get("web_url"),
                                   "labels": [str(label) for label in i.get("labels") or []]}
            if len(out) < 100:
                break
            page += 1
        return found

    def create(self, title, body, label, attach):
        return self.run(["issue", "create", "-R", self.target, "--title", title, "--description", body, "--yes",
                         "--no-editor"] + (["--label", label] if label else []) + attach)

    def close(self, number, comment):
        self.run(["issue", "note", str(number), "-R", self.target, "--message", comment])
        self.run(["issue", "close", str(number), "-R", self.target])

    def reopen(self, number):
        self.run(["issue", "reopen", str(number), "-R", self.target])

    def comment(self, number, body, attach):
        self.run(["issue", "note", str(number), "-R", self.target, "--message", body] + attach)


def platform_of(folder):
    """The project's issue platform (GitHub or GitLab instance) from its git remote "origin", or None. Cached."""
    hit = _repo_cache.get(folder)
    if hit and time.time() - hit[0] < 60:
        return hit[1]
    found = None
    try:
        url = subprocess.run(["git", "-C", folder, "remote", "get-url", "origin"], capture_output=True, text=True,
                             timeout=5).stdout.strip()
        m = REMOTE.match(url)
        if m:
            host, path = m.group(1).lower(), m.group(2).strip("/")
            gitlab_host = (names.env("GITLAB_HOST") or os.environ.get("GITLAB_HOST") or "").lower()
            gitlab_host = re.sub(r"^https?://", "", gitlab_host).strip("/")
            if host == "github.com" and path.count("/") == 1:
                found = GitHub(host, path)
            elif "gitlab" in host or (gitlab_host and host == gitlab_host):
                found = GitLab(host, path)
    except (OSError, subprocess.SubprocessError):
        pass
    _repo_cache[folder] = (time.time(), found)
    return found


def info(folder):
    """For the plan page: {"repo", "url", "platform", "name"} when the project's issues can sync, else None."""
    p = platform_of(folder)
    return {"repo": p.repo, "url": p.url, "platform": p.cli, "name": p.name} if p else None


def _issue_body(bug, uploaded=()):
    parts = [bug.get("detail") or ""]
    if bug.get("reported") and bug["reported"].strip() not in (bug.get("detail") or "", bug.get("title") or ""):
        parts.append("**Reported as:**\n" + "\n".join("> " + line for line in bug["reported"].splitlines()))
    questions = bug.get("questions") or []
    if questions:
        parts.append("**Open questions:**\n" + "\n".join(
            f"- {q['question']}" + (f" Answer: {q['answer']}" if q.get("answer") else "") for q in questions))
    gone = [f for f in bug.get("files") or [] if f not in uploaded]
    if gone:
        parts.append("**Screenshots not uploaded** (in the project's ai-exchange/inbox/): " + ", ".join(Path(f).name for f in gone))
    parts.append(f"_From Agentcrowsnest, bug #{bug['number']} ({bug['uid']})._")
    return "\n\n".join(p for p in parts if p.strip())


def _create_issue(platform, bug, folder, notes):
    """A new issue for the bug, with its screenshots attached. Returns (number, address, uploaded files)."""
    present = [f for f in bug.get("files") or [] if os.path.isfile(os.path.join(folder, f))]
    attach = _attach_args(folder, present)
    label = "bug"
    while True:
        try:
            out = platform.create(bug["title"], _issue_body(bug, present if attach else ()), label, attach)
            break
        except CliFailed as e:
            if attach and _unknown_attach(e):
                attach = []  # an older CLI: the issue names the screenshots instead
                if platform.no_attach not in notes:
                    notes.append(platform.no_attach)
            elif label and "label" in str(e).lower():
                label = ""  # a repository without a "bug" label
            elif "/issues/" in e.stdout:
                out = e.stdout  # the issue is there; an upload failed
                notes.append(f"Bug #{bug['number']}: a screenshot couldn't be uploaded ({e}).")
                break
            else:
                raise
    url = next((line.strip() for line in reversed(out.strip().splitlines()) if "/issues/" in line), "")
    m = re.search(r"/issues/(\d+)", url)
    if not m:
        raise RuntimeError(f"unexpected answer from {platform.cli}: {out.strip()[-200:]}")
    return int(m.group(1)), re.search(r"https?://\S+/issues/\d+", url).group(0), (present if attach else [])


def _upload_missing(platform, folder, bug, notes):
    """Screenshots the bug's issue doesn't have yet (added later, or made before uploads): one comment with them.
    Returns the files that are now uploaded."""
    done = set(bug.get("issue_files") or [])
    todo = [f for f in bug.get("files") or [] if f not in done and os.path.isfile(os.path.join(folder, f))]
    if not todo or platform.no_attach in notes:
        return None
    try:
        platform.comment(bug["issue"], f"Screenshots from Agentcrowsnest (bug #{bug['number']}):", _attach_args(folder, todo))
    except CliFailed as e:
        if _unknown_attach(e):
            notes.append(platform.no_attach)
            return None
        if "/issues/" not in e.stdout:
            raise
        notes.append(f"Bug #{bug['number']}: a screenshot couldn't be uploaded ({e}).")
    return sorted(done | set(todo))


def sync(folder, store_module):
    """Sync one project. Returns what happened: lists of bug and issue numbers, and errors that didn't stop it."""
    platform = platform_of(folder)
    if not platform:
        raise SyncError("This project isn't connected to GitHub or GitLab (its git remote origin is on neither).")
    with _locks_guard:
        lock = _locks.setdefault(folder, threading.Lock())
    if not lock.acquire(blocking=False):
        raise SyncError("A sync for this project is already running.")
    try:
        return _sync(folder, platform, store_module)
    finally:
        lock.release()


def _ours(platform, url):
    """Whether an issue address belongs to this repository (not the one the project had before a move)."""
    return not url or url.lower().startswith(platform.url.lower() + "/")


def _marked_uid(issue):
    """The unique id of the bug an issue was made from (ours or a teammate's), or None."""
    found = MARK.findall(issue.get("body") or "")
    return (found[-1] or None) if found else None


def _sync(folder, platform, store_module):
    try:
        issues = platform.issues()
    except CliFailed as e:
        raise SyncError(f"Couldn't read the issues of {platform.repo}: {e}")
    done = {"repo": platform.repo, "platform": platform.name, "issues_created": [], "bugs_imported": [], "issues_closed": [],
            "issues_reopened": [], "bugs_fixed": [], "bugs_reopened": [], "issues_gone": [], "screenshots_uploaded": [],
            "errors": []}
    notes = done["errors"]
    name = platform.name
    with store_module.Store() as db:
        project = db.project(folder)
        bugs = db.bugs(project, include_fixed=True)
        linked = {b["issue"] for b in bugs if b.get("issue") and _ours(platform, b.get("issue_url"))}
        linked |= {d["issue"] for d in db.deleted_bugs(project) if d.get("issue") and _ours(platform, d.get("issue_url"))}
        by_uid = {b["uid"]: b for b in bugs}
        own = set(by_uid) | {d["uid"] for d in db.deleted_bugs(project) if d.get("uid")}
        # An issue a sync made whose answer got lost (it names its bug): link it instead of making a second one.
        for number, issue in sorted(issues.items()):
            bug = by_uid.get(_marked_uid(issue))
            if bug and not bug.get("issue") and number not in linked:
                db.link_bug_issue(project, bug["number"], number, issue.get("url"), bug["status"], issue["state"])
                bug.update(issue=number, issue_url=issue.get("url"), synced_status=bug["status"], synced_state=issue["state"])
                linked.add(number)
        for bug in bugs:
            n = bug["number"]
            if bug.get("issue") and not _ours(platform, bug.get("issue_url")):
                continue  # linked to an issue on another platform or repository: left as it is
            try:
                if not bug.get("issue"):
                    if bug["status"] != "open":
                        continue  # fixed before the project was connected: no new issue for it
                    number, url, uploaded = _create_issue(platform, bug, folder, notes)
                    db.link_bug_issue(project, n, number, url, "open", "OPEN")
                    if uploaded:
                        db.set_bug_issue_files(project, n, uploaded)
                    done["issues_created"].append({"bug": n, "issue": number, "url": url, "screenshots": len(uploaded)})
                    continue
                issue = issues.get(bug["issue"])
                if issue is None:
                    done["issues_gone"].append({"bug": n, "issue": bug["issue"]})  # deleted or moved: the bug stays
                    continue
                status, state = bug["status"], issue["state"]
                bug_changed = status != (bug.get("synced_status") or status)
                issue_changed = state != (bug.get("synced_state") or state)
                if status == "fixed" and state == "OPEN":
                    if issue_changed and not bug_changed:  # reopened on the platform
                        db.reopen_bug(project, n)
                        status = "open"
                        done["bugs_reopened"].append({"bug": n, "issue": issue["number"]})
                    else:
                        platform.close(issue["number"], f"Fixed: {bug.get('fix') or 'marked fixed in Agentcrowsnest'}")
                        state = "CLOSED"
                        done["issues_closed"].append({"bug": n, "issue": issue["number"]})
                elif status == "open" and state == "CLOSED":
                    if bug_changed:  # reopened here (if the issue was closed meanwhile too, open wins)
                        platform.reopen(issue["number"])
                        state = "OPEN"
                        done["issues_reopened"].append({"bug": n, "issue": issue["number"]})
                    else:
                        db.fix_bug(project, n, f"Closed on {name} (#{issue['number']})")
                        status = "fixed"
                        done["bugs_fixed"].append({"bug": n, "issue": issue["number"]})
                db.link_bug_issue(project, n, issue["number"], issue.get("url") or bug.get("issue_url"), status, state)
                uploaded = _upload_missing(platform, folder, bug, notes)
                if uploaded is not None:
                    db.set_bug_issue_files(project, n, uploaded)
                    done["screenshots_uploaded"].append({"bug": n, "issue": issue["number"],
                                                         "count": len(uploaded) - len(bug.get("issue_files") or [])})
            except (RuntimeError, store_module.PlanError) as e:
                done["errors"].append(f"Bug #{n}: {e}")
        for number, issue in sorted(issues.items()):
            labels = {label.lower() for label in issue.get("labels") or []}
            if number in linked or issue["state"] != "OPEN" or "bug" not in labels:
                continue
            if _marked_uid(issue) in own:
                continue  # made from one of our bugs (also a deleted one): never a second bug from it
            try:
                bug = db.add_bug(project, issue["title"] or f"Issue #{number}", MARK.sub("", issue.get("body") or "").strip()[:5000] or None)
                db.link_bug_issue(project, bug["number"], number, issue.get("url"), "open", "OPEN")
                done["bugs_imported"].append({"bug": bug["number"], "issue": number})
            except (RuntimeError, store_module.PlanError) as e:
                done["errors"].append(f"Issue #{number}: {e}")
    return done

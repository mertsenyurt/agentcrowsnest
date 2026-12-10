# SPDX-FileCopyrightText: 2026 Mert Şenyurt
# SPDX-License-Identifier: Apache-2.0
"""The plans database: plans, their steps and links, open decisions, things to know and bugs, for every project.

One SQLite file for all projects, in the helper's state folder (~/.local/state/agentcrowsnest/plans.db, or
$AGENTCROWSNEST_STATE/plans.db). It is the only copy: nothing is written into the projects, switching git branches
doesn't change the plans, and a shared team database can take its place later. Everything that reads or writes
plans goes through this module (the plans command, the overview helper, the session start hook), so that swap
stays here.

Values in and out are plain dicts. Projects are known by their folder; plans by a short id per project (e.g.
"plans-db"); steps by their number in the plan (1, 2, ...); decisions, notes and bugs by a number. Plans and steps can
carry references to the work in git: pull requests, commits, branches.

Rules kept here, whoever calls:
- plan status: future, current or done; step status: todo, current or done;
- at most one current plan per project;
- a plan gets its started date when it becomes current and its finished date when it's done;
- a step that becomes current makes its plan current (if no other plan is);
- finished plans can't be removed (history stays).

Works with the Python that comes with macOS (3.9) and SQLite 3.31 or newer.
"""
import datetime
import json
import os
import re
import secrets
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "hooks"))
import names  # noqa: E402  (../hooks/names.py: the state folder, also under its name from before the rename)

SCHEMA_VERSION = 9  # 2: refs, 3: bugs, 4: bugs reported by the user (their words, files, organized) and questions,
                    # 5: bugs linked to GitHub issues, 6: screenshots uploaded to the issue, 7: deleted bugs,
                    # 8: old plan ids (renamed or removed plans), 9: bugs' unique ids (uid)
PLAN_STATUS = ("future", "current", "done")
STEP_STATUS = ("todo", "current", "done")
PLAN_FIELDS = ("title", "summary", "status", "started", "finished")
STEP_FIELDS = ("title", "status", "detail", "note")
REF_KINDS = ("pr", "commit", "branch")

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS projects (
    id INTEGER PRIMARY KEY,
    path TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    created TEXT NOT NULL,
    updated TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS plans (
    id INTEGER PRIMARY KEY,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    slug TEXT NOT NULL,
    position INTEGER NOT NULL,
    title TEXT NOT NULL,
    summary TEXT,
    status TEXT NOT NULL CHECK (status IN ('future', 'current', 'done')),
    started TEXT,
    finished TEXT,
    created TEXT NOT NULL,
    updated TEXT NOT NULL,
    steps_planned INTEGER NOT NULL DEFAULT 1,
    UNIQUE (project_id, slug)
);
CREATE TABLE IF NOT EXISTS steps (
    id INTEGER PRIMARY KEY,
    plan_id INTEGER NOT NULL REFERENCES plans(id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    title TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('todo', 'current', 'done')),
    detail TEXT,
    note TEXT,
    updated TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS links (
    id INTEGER PRIMARY KEY,
    plan_id INTEGER NOT NULL REFERENCES plans(id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    label TEXT NOT NULL,
    href TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS decisions (
    id INTEGER PRIMARY KEY,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    plan_id INTEGER REFERENCES plans(id) ON DELETE SET NULL,
    step_id INTEGER REFERENCES steps(id) ON DELETE SET NULL,
    title TEXT NOT NULL,
    detail TEXT,
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'decided')),
    answer TEXT,
    created TEXT NOT NULL,
    decided TEXT
);
CREATE TABLE IF NOT EXISTS notes (
    id INTEGER PRIMARY KEY,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    plan_id INTEGER REFERENCES plans(id) ON DELETE SET NULL,
    step_id INTEGER REFERENCES steps(id) ON DELETE SET NULL,
    title TEXT NOT NULL,
    detail TEXT,
    created TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS bugs (
    id INTEGER PRIMARY KEY,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    plan_id INTEGER REFERENCES plans(id) ON DELETE SET NULL,
    step_id INTEGER REFERENCES steps(id) ON DELETE SET NULL,
    title TEXT NOT NULL,
    detail TEXT,
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'fixed')),
    fix TEXT,
    created TEXT NOT NULL,
    fixed TEXT,
    reported TEXT,
    files TEXT,
    organized TEXT,
    issue INTEGER,
    issue_url TEXT,
    synced_status TEXT,
    synced_state TEXT,
    synced TEXT,
    issue_files TEXT,
    uid TEXT
);
CREATE TABLE IF NOT EXISTS plan_ids (
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    slug TEXT NOT NULL,
    plan_id INTEGER REFERENCES plans(id) ON DELETE SET NULL,
    title TEXT,
    retired TEXT NOT NULL,
    PRIMARY KEY (project_id, slug)
);
CREATE TABLE IF NOT EXISTS deleted_bugs (
    id INTEGER PRIMARY KEY,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    issue INTEGER,
    issue_url TEXT,
    deleted TEXT NOT NULL,
    uid TEXT
);
CREATE TABLE IF NOT EXISTS bug_questions (
    id INTEGER PRIMARY KEY,
    bug_id INTEGER NOT NULL REFERENCES bugs(id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    question TEXT NOT NULL,
    answer TEXT,
    asked TEXT NOT NULL,
    answered TEXT
);
CREATE TABLE IF NOT EXISTS refs (
    id INTEGER PRIMARY KEY,
    plan_id INTEGER NOT NULL REFERENCES plans(id) ON DELETE CASCADE,
    step_id INTEGER REFERENCES steps(id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK (kind IN ('pr', 'commit', 'branch')),
    value TEXT NOT NULL,
    url TEXT,
    created TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS refs_by_plan ON refs (plan_id);
CREATE INDEX IF NOT EXISTS plans_by_project ON plans (project_id, position);
CREATE INDEX IF NOT EXISTS steps_by_plan ON steps (plan_id, position);
CREATE INDEX IF NOT EXISTS links_by_plan ON links (plan_id, position);
CREATE INDEX IF NOT EXISTS decisions_by_project ON decisions (project_id, status);
CREATE INDEX IF NOT EXISTS notes_by_project ON notes (project_id);
CREATE INDEX IF NOT EXISTS bugs_by_project ON bugs (project_id, status);
CREATE INDEX IF NOT EXISTS questions_by_bug ON bug_questions (bug_id, position);
"""


class PlanError(ValueError):
    """Something the caller asked for breaks a rule or names something that isn't there. The message says what."""


def state_dir():
    return names.state_dir()


def default_path():
    return state_dir() / "plans.db"


def now():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def today():
    return datetime.date.today().isoformat()


def new_uid():
    """A bug's unique id. Numbers are only unique in one database; in an issue, this one says whose bug it is."""
    return secrets.token_hex(5)


def slugify(text):
    slug = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return slug[:40].rstrip("-") or "plan"


def _check_slug(slug):
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,59}", slug or ""):
        raise PlanError(f"plan id {slug!r}: use lower-case letters, digits and dashes (e.g. 'remote-dashboard')")
    if slug == "current":
        raise PlanError("'current' is a reserved word (it means the plan in progress)")
    if re.fullmatch(r"(bug|decision|note)s?-?\d+", slug):
        raise PlanError(f"plan id {slug!r} looks like the id of a bug, decision or thing to know; pick another")
    return slug


def _check_date(value, what):
    if value in (None, ""):
        return None
    try:
        datetime.date.fromisoformat(value)
    except (TypeError, ValueError):
        raise PlanError(f"{what} {value!r}: use YYYY-MM-DD") from None
    return value


def _text(value, what, required=False):
    if value is None:
        if required:
            raise PlanError(f"{what} is missing")
        return None
    if not isinstance(value, str):
        raise PlanError(f"{what} must be text")
    value = value.strip()
    if required and not value:
        raise PlanError(f"{what} is empty")
    return value or None


def _check_ref(kind, value, url=None):
    """A reference made tidy: ("pr", "15", url) etc. Raises PlanError when it can't be one."""
    if kind not in REF_KINDS:
        raise PlanError(f"reference kind {kind!r}: use one of {', '.join(REF_KINDS)}")
    value = _text(value if value is None else str(value), "reference", True)
    if kind == "pr":
        value = value.lstrip("#")
        if not value.isdigit():
            raise PlanError(f"pull request {value!r}: use its number (e.g. 15)")
    if kind == "commit":
        value = value.lower()
        if not re.fullmatch(r"[0-9a-f]{4,40}", value):
            raise PlanError(f"commit {value!r}: use its id (e.g. 3614702)")
    url = _text(url, "address")
    if url and not re.match(r"https?://", url):
        raise PlanError("the address must start with http:// or https://")
    return kind, value, url


class Store:
    """The plans database. Open one per command or request; it's cheap.

    with Store() as db:
        project = db.project("/path/to/project")
        db.add_plan(project, {"title": "Search", "steps": [{"title": "Index"}]})
    """

    def __init__(self, path=None):
        self.path = Path(path) if path else default_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.path), timeout=5, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA busy_timeout = 5000")
        self.conn.execute("PRAGMA foreign_keys = ON")
        try:
            self.conn.execute("PRAGMA journal_mode = WAL")  # readers don't wait for a writer
        except sqlite3.OperationalError:
            pass  # e.g. a file system without shared memory: the default journal works too
        self._migrate()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        self.conn.close()

    # ---------- low level ----------

    def _migrate(self):
        row = None
        try:
            row = self.conn.execute("SELECT value FROM meta WHERE key = 'schema'").fetchone()
        except sqlite3.OperationalError:
            pass
        version = int(row[0]) if row else 0
        if version > SCHEMA_VERSION:
            raise PlanError(f"{self.path} was made by a newer version (schema {version}); update Agentcrowsnest")
        if version < SCHEMA_VERSION:
            with self._write():
                # Columns added to a table that may already be there (CREATE TABLE IF NOT EXISTS leaves it as it is).
                have = {r[1] for r in self.conn.execute("PRAGMA table_info(bugs)")}
                if have:
                    for column, kind in (("reported", "TEXT"), ("files", "TEXT"), ("organized", "TEXT"), ("issue", "INTEGER"),
                                         ("issue_url", "TEXT"), ("synced_status", "TEXT"), ("synced_state", "TEXT"), ("synced", "TEXT"), ("issue_files", "TEXT"), ("uid", "TEXT")):
                        if column not in have:
                            self.conn.execute(f"ALTER TABLE bugs ADD COLUMN {column} {kind}")
                    for row in self.conn.execute("SELECT id FROM bugs WHERE uid IS NULL").fetchall():
                        self.conn.execute("UPDATE bugs SET uid = ? WHERE id = ?", (new_uid(), row[0]))
                have = {r[1] for r in self.conn.execute("PRAGMA table_info(deleted_bugs)")}
                if have and "uid" not in have:
                    self.conn.execute("ALTER TABLE deleted_bugs ADD COLUMN uid TEXT")
                for statement in SCHEMA.split(";"):
                    if statement.strip():
                        self.conn.execute(statement)
                self.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('schema', ?)", (str(SCHEMA_VERSION),))
            try:
                os.chmod(self.path, 0o600)
            except OSError:
                pass

    class _Tx:
        def __init__(self, conn):
            self.conn = conn

        def __enter__(self):
            self.conn.execute("BEGIN IMMEDIATE")  # one writer at a time; others wait (busy_timeout)

        def __exit__(self, kind, *exc):
            self.conn.execute("ROLLBACK" if kind else "COMMIT")

    def _write(self):
        return Store._Tx(self.conn)

    def _one(self, sql, args=()):
        return self.conn.execute(sql, args).fetchone()

    def _all(self, sql, args=()):
        return self.conn.execute(sql, args).fetchall()

    def _touch(self, project_id, plan_id=None):
        stamp = now()
        self.conn.execute("UPDATE projects SET updated = ? WHERE id = ?", (stamp, project_id))
        if plan_id is not None:
            self.conn.execute("UPDATE plans SET updated = ? WHERE id = ?", (stamp, plan_id))

    # ---------- projects ----------

    def project(self, path, create=True):
        """The project for a folder: {"id", "path", "name", "created", "updated"}; None if unknown and not create."""
        path = os.path.realpath(str(path))
        row = self._one("SELECT * FROM projects WHERE path = ?", (path,))
        if row is None and create:
            stamp = now()
            with self._write():
                self.conn.execute("INSERT OR IGNORE INTO projects (path, name, created, updated) VALUES (?, ?, ?, ?)",
                                  (path, os.path.basename(path) or path, stamp, stamp))
            row = self._one("SELECT * FROM projects WHERE path = ?", (path,))
        return dict(row) if row else None

    def projects(self):
        return [dict(r) for r in self._all("SELECT * FROM projects ORDER BY name")]

    # ---------- reading plans ----------

    def _plan_row(self, project, ref):
        """A plan row by its id ("plans-db"), "current", or its number in the list (1 = first)."""
        pid = project["id"]
        if ref in (None, "", "current"):
            row = self._one("SELECT * FROM plans WHERE project_id = ? AND status = 'current'", (pid,))
            if row is None:
                raise PlanError("no plan is in progress")
            return row
        row = self._one("SELECT * FROM plans WHERE project_id = ? AND slug = ?", (pid, str(ref)))
        if row is None:  # an id the plan had before it was renamed
            old = self._one("SELECT plan_id FROM plan_ids WHERE project_id = ? AND slug = ?", (pid, str(ref)))
            row = old and old["plan_id"] and self._one("SELECT * FROM plans WHERE id = ?", (old["plan_id"],))
        if not row:
            raise PlanError(f"no plan {ref!r} in {project['name']} (see: plans list)")
        return row

    def _slug_taken(self, project, slug):
        """A plan id in use, or used before (a renamed or removed plan keeps its old id): never given out again."""
        return bool(self._one("SELECT 1 FROM plans WHERE project_id = ? AND slug = ?", (project["id"], slug)) or
                    self._one("SELECT 1 FROM plan_ids WHERE project_id = ? AND slug = ?", (project["id"], slug)))

    def _retire_slug(self, project, slug, plan_id, title):
        self.conn.execute("INSERT OR REPLACE INTO plan_ids (project_id, slug, plan_id, title, retired) VALUES (?, ?, ?, ?, ?)",
                          (project["id"], slug, plan_id, title, now()))

    def _next_number(self, kind, table):
        """A new number for a bug, decision or note: higher than any ever given (kept in meta), so a number is
        never reused, also after deletions."""
        key = f"next_{kind}"
        stored = self._one("SELECT value FROM meta WHERE key = ?", (key,))
        highest = self._one(f"SELECT MAX(id) FROM {table}")[0] or 0
        if table == "bugs":
            highest = max(highest, self._one("SELECT MAX(id) FROM deleted_bugs")[0] or 0)
        number = max(int(stored["value"]) if stored else 0, highest + 1)
        self.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (key, str(number + 1)))
        return number

    def _step_row(self, plan_row, number):
        try:
            number = int(number)
        except (TypeError, ValueError):
            raise PlanError(f"step {number!r}: use the step's number (1, 2, ...)") from None
        row = self._one("SELECT * FROM steps WHERE plan_id = ? AND position = ?", (plan_row["id"], number))
        if row is None:
            count = self._one("SELECT COUNT(*) FROM steps WHERE plan_id = ?", (plan_row["id"],))[0]
            raise PlanError(f"plan {plan_row['slug']!r} has no step {number} (it has {count})")
        return row

    def _plan_dict(self, row, full=True):
        plan = {"id": row["slug"], "title": row["title"], "status": row["status"], "summary": row["summary"],
                "started": row["started"], "finished": row["finished"], "updated": row["updated"]}
        if not full:
            return plan
        if row["steps_planned"]:
            plan["steps"] = [{"number": s["position"], "title": s["title"], "status": s["status"],
                              "detail": s["detail"], "note": s["note"]}
                             for s in self._all("SELECT * FROM steps WHERE plan_id = ? ORDER BY position", (row["id"],))]
        else:
            plan["steps"] = None
        plan["links"] = [{"label": l["label"], "href": l["href"]}
                         for l in self._all("SELECT * FROM links WHERE plan_id = ? ORDER BY position", (row["id"],))]
        refs = self._all("SELECT r.kind, r.value, r.url, s.position FROM refs r LEFT JOIN steps s ON s.id = r.step_id "
                         "WHERE r.plan_id = ? ORDER BY r.id", (row["id"],))
        plan["refs"] = [{"kind": r["kind"], "value": r["value"], "url": r["url"]} for r in refs if r["position"] is None]
        for step in plan["steps"] or []:
            step["refs"] = [{"kind": r["kind"], "value": r["value"], "url": r["url"]}
                            for r in refs if r["position"] == step["number"]]
        return plan

    def plan(self, project, ref="current"):
        return self._plan_dict(self._plan_row(project, ref))

    def plans(self, project, done_limit=None, done_offset=0):
        """All plans in their order: current and future ones, then finished ones newest first.

        done_limit/done_offset page through the finished ones ("Load more"). Returns
        {"plans": [...], "done_total": n, "done_more": bool}."""
        pid = project["id"]
        open_rows = self._all("SELECT * FROM plans WHERE project_id = ? AND status != 'done' "
                              "ORDER BY CASE status WHEN 'current' THEN 0 ELSE 1 END, position", (pid,))
        done_sql = ("SELECT * FROM plans WHERE project_id = ? AND status = 'done' "
                    "ORDER BY COALESCE(finished, '') DESC, position DESC")
        args = [pid]
        if done_limit is not None:
            done_sql += " LIMIT ? OFFSET ?"
            args += [int(done_limit), int(done_offset)]
        done_rows = self._all(done_sql, args)
        done_total = self._one("SELECT COUNT(*) FROM plans WHERE project_id = ? AND status = 'done'", (pid,))[0]
        return {"plans": [self._plan_dict(r) for r in list(open_rows) + list(done_rows)],
                "done_total": done_total, "done_more": int(done_offset) + len(done_rows) < done_total}

    def summary(self, project):
        """Where the work stands, for the session start line: None when no plan is in progress."""
        row = self._one("SELECT * FROM plans WHERE project_id = ? AND status = 'current'", (project["id"],))
        if row is None:
            return None
        steps = self._all("SELECT position, title, status FROM steps WHERE plan_id = ? ORDER BY position", (row["id"],))
        done = sum(1 for s in steps if s["status"] == "done")
        step = next((s for s in steps if s["status"] == "current"), None)
        upcoming = step is None
        if step is None:
            step = next((s for s in steps if s["status"] == "todo"), None)
        return {"plan": row["slug"], "title": row["title"], "steps": len(steps) if row["steps_planned"] else None,
                "done": done, "step": dict(step) if step else None, "step_is_next": upcoming and step is not None,
                "updated": row["updated"]}

    # ---------- writing plans ----------

    def _check_one_current(self, project, plan_id, force):
        other = self._one("SELECT id, slug FROM plans WHERE project_id = ? AND status = 'current' AND id != ?",
                          (project["id"], plan_id or -1))
        if other is None:
            return
        if not force:
            raise PlanError(f"plan {other['slug']!r} is in progress; only one plan can be. Finish it first "
                            f"(status done), set it back to future, or use --force to set it back to future")
        self.conn.execute("UPDATE plans SET status = 'future', updated = ? WHERE id = ?", (now(), other["id"]))

    def _position_after(self, project, after):
        """The position for a new or moved plan: after the plan named, first ("first"), or at the end (None)."""
        pid = project["id"]
        if after == "first":
            self.conn.execute("UPDATE plans SET position = position + 1 WHERE project_id = ?", (pid,))
            return 1
        if after:
            row = self._plan_row(project, after)
            self.conn.execute("UPDATE plans SET position = position + 1 WHERE project_id = ? AND position > ?",
                              (pid, row["position"]))
            return row["position"] + 1
        return (self._one("SELECT MAX(position) FROM plans WHERE project_id = ?", (pid,))[0] or 0) + 1

    def add_plan(self, project, data, after=None, force=False):
        """A new plan from a dict:
        {"id"?, "title", "summary"?, "status"? (future), "started"?, "finished"?,
         "steps"?: [{"title", "status"?, "detail"?, "note"?, "refs"?}] or None (not planned yet),
         "links"?: [{"label", "href"}], "refs"?: [{"kind": "pr"|"commit"|"branch", "value", "url"?}]}.
        Returns the plan as plan() does."""
        if not isinstance(data, dict):
            raise PlanError("a plan must be an object with at least a title")
        title = _text(data.get("title"), "title", required=True)
        slug = _check_slug(data.get("id") or slugify(title))
        status = data.get("status") or "future"
        if status not in PLAN_STATUS:
            raise PlanError(f"plan status {status!r}: use one of {', '.join(PLAN_STATUS)}")
        steps = data.get("steps", [])
        if steps is not None and not isinstance(steps, list):
            raise PlanError("steps must be a list (or null when they aren't planned yet)")
        links = data.get("links") or []
        if not isinstance(links, list):
            raise PlanError("links must be a list of {label, href}")
        refs = [(r, None) for r in data.get("refs") or []]
        refs += [(r, i) for i, step in enumerate(steps or [], 1) if isinstance(step, dict) for r in step.get("refs") or []]
        if any(not isinstance(r, dict) for r, _ in refs):
            raise PlanError("each reference must be {kind, value, url?}")
        refs = [(_check_ref(r.get("kind"), r.get("value"), r.get("url")), number) for r, number in refs]
        started = _check_date(data.get("started"), "started")
        finished = _check_date(data.get("finished"), "finished")
        if status == "current" and not started:
            started = today()
        if status == "done" and not finished:
            finished = today()
        stamp = now()
        with self._write():
            if self._slug_taken(project, slug):
                raise PlanError(f"there is (or was) already a plan {slug!r} in {project['name']}; give this one another id")
            if status == "current":
                self._check_one_current(project, None, force)
            position = self._position_after(project, after)
            cur = self.conn.execute(
                "INSERT INTO plans (project_id, slug, position, title, summary, status, started, finished, created, "
                "updated, steps_planned) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (project["id"], slug, position, title, _text(data.get("summary"), "summary"), status, started, finished,
                 stamp, stamp, 0 if steps is None else 1))
            plan_id = cur.lastrowid
            step_ids = {}
            for i, step in enumerate(steps or [], 1):
                step_ids[i] = self._insert_step(plan_id, i, step if isinstance(step, dict) else {"title": step})
            for (kind, value, url), number in dict.fromkeys(refs):
                self.conn.execute("INSERT INTO refs (plan_id, step_id, kind, value, url, created) VALUES (?, ?, ?, ?, ?, ?)",
                                  (plan_id, step_ids.get(number), kind, value, url, stamp))
            for i, link in enumerate(links, 1):
                if not isinstance(link, dict):
                    raise PlanError("each link must be {label, href}")
                self.conn.execute("INSERT INTO links (plan_id, position, label, href) VALUES (?, ?, ?, ?)",
                                  (plan_id, i, _text(link.get("label"), "link label", True),
                                   _text(link.get("href"), "link address", True)))
            self._touch(project["id"])
        return self.plan(project, slug)

    def _insert_step(self, plan_id, position, step):
        status = step.get("status") or "todo"
        if status not in STEP_STATUS:
            raise PlanError(f"step status {status!r}: use one of {', '.join(STEP_STATUS)}")
        return self.conn.execute("INSERT INTO steps (plan_id, position, title, status, detail, note, updated) "
                                 "VALUES (?, ?, ?, ?, ?, ?, ?)",
                                 (plan_id, position, _text(step.get("title"), "step title", True), status,
                                  _text(step.get("detail"), "detail"), _text(step.get("note"), "note"), now())).lastrowid

    def update_plan(self, project, ref, changes, force=False):
        """Change a plan's fields (title, summary, status, started, finished), its id ("id"), or its place
        ("after": a plan id or "first"). Returns the plan."""
        unknown = set(changes) - set(PLAN_FIELDS) - {"id", "after"}
        if unknown:
            raise PlanError(f"unknown plan field(s): {', '.join(sorted(unknown))}")
        with self._write():
            row = self._plan_row(project, ref)
            sets = {}
            for key in ("title", "summary"):
                if key in changes:
                    sets[key] = _text(changes[key], key, required=(key == "title"))
            for key in ("started", "finished"):
                if key in changes:
                    sets[key] = _check_date(changes[key], key)
            status = changes.get("status")
            if status is not None:
                if status not in PLAN_STATUS:
                    raise PlanError(f"plan status {status!r}: use one of {', '.join(PLAN_STATUS)}")
                if status == "current":
                    self._check_one_current(project, row["id"], force)
                    if not (sets.get("started") or row["started"]):
                        sets["started"] = today()
                if status == "done" and not (sets.get("finished") or row["finished"]):
                    sets["finished"] = today()
                if status != "done" and "finished" not in changes:
                    sets["finished"] = None
                sets["status"] = status
            slug = row["slug"]
            if changes.get("id") and changes["id"] != slug:
                slug = _check_slug(changes["id"])
                if self._slug_taken(project, slug):
                    raise PlanError(f"there is (or was) already a plan {slug!r}")
                self._retire_slug(project, row["slug"], row["id"], row["title"])  # the old id keeps leading here
                sets["slug"] = slug
            if "after" in changes:
                if changes["after"] == row["slug"]:
                    raise PlanError("a plan can't move after itself")
                self.conn.execute("UPDATE plans SET position = -1 WHERE id = ?", (row["id"],))
                self.conn.execute("UPDATE plans SET position = position - 1 WHERE project_id = ? AND position > ?",
                                  (project["id"], row["position"]))
                sets["position"] = self._position_after(project, changes["after"])
            if sets:
                self.conn.execute(f"UPDATE plans SET {', '.join(k + ' = ?' for k in sets)} WHERE id = ?",
                                  (*sets.values(), row["id"]))
            self._touch(project["id"], row["id"])
        return self.plan(project, slug)

    def remove_plan(self, project, ref):
        """Remove a plan that isn't finished (finished plans are history and stay)."""
        with self._write():
            row = self._plan_row(project, ref)
            if row["status"] == "done":
                raise PlanError(f"plan {row['slug']!r} is finished; finished plans stay as history")
            self._retire_slug(project, row["slug"], None, row["title"])  # its id isn't given to another plan
            self.conn.execute("DELETE FROM plans WHERE id = ?", (row["id"],))
            self.conn.execute("UPDATE plans SET position = position - 1 WHERE project_id = ? AND position > ?",
                              (project["id"], row["position"]))
            self._touch(project["id"])
        return row["slug"]

    # ---------- steps ----------

    def add_step(self, project, ref, step, at=None):
        """Add a step ({"title", "status"?, "detail"?, "note"?}) at number `at` (default: at the end)."""
        with self._write():
            row = self._plan_row(project, ref)
            count = self._one("SELECT COUNT(*) FROM steps WHERE plan_id = ?", (row["id"],))[0]
            position = count + 1 if at is None else max(1, min(int(at), count + 1))
            self.conn.execute("UPDATE steps SET position = position + 1 WHERE plan_id = ? AND position >= ?",
                              (row["id"], position))
            self._insert_step(row["id"], position, step)
            self.conn.execute("UPDATE plans SET steps_planned = 1 WHERE id = ?", (row["id"],))
            if step.get("status") == "current":
                self._plan_follows_step(project, row)
            self._touch(project["id"], row["id"])
        return self.plan(project, row["slug"])

    def update_step(self, project, ref, number, changes, force=False):
        """Change a step's title, status, detail or note. A step that becomes current makes its plan current."""
        unknown = set(changes) - set(STEP_FIELDS)
        if unknown:
            raise PlanError(f"unknown step field(s): {', '.join(sorted(unknown))}")
        with self._write():
            row = self._plan_row(project, ref)
            step = self._step_row(row, number)
            sets = {}
            for key in ("title", "detail", "note"):
                if key in changes:
                    sets[key] = _text(changes[key], key, required=(key == "title"))
            status = changes.get("status")
            if status is not None:
                if status not in STEP_STATUS:
                    raise PlanError(f"step status {status!r}: use one of {', '.join(STEP_STATUS)}")
                sets["status"] = status
            if sets:
                sets["updated"] = now()
                self.conn.execute(f"UPDATE steps SET {', '.join(k + ' = ?' for k in sets)} WHERE id = ?",
                                  (*sets.values(), step["id"]))
            if status == "current":
                self._plan_follows_step(project, row, force)
            self._touch(project["id"], row["id"])
        return self.plan(project, row["slug"])

    def move_step(self, project, ref, number, after):
        """Move step `number` (1-based) to come after step `after` (1-based); after=0 means first.
        Only todo steps can be moved."""
        with self._write():
            row = self._plan_row(project, ref)
            step = self._step_row(row, number)
            if step["status"] != "todo":
                raise PlanError("only todo steps can be reordered")
            plan_id = row["id"]
            pos = step["position"]
            self.conn.execute("UPDATE steps SET position = position - 1 WHERE plan_id = ? AND position > ?",
                              (plan_id, pos))
            if after == 0:
                self.conn.execute("UPDATE steps SET position = position + 1 WHERE plan_id = ?", (plan_id,))
                new_pos = 1
            else:
                target_pos = after if after < pos else after - 1
                self.conn.execute("UPDATE steps SET position = position + 1 WHERE plan_id = ? AND position > ?",
                                  (plan_id, target_pos))
                new_pos = target_pos + 1
            self.conn.execute("UPDATE steps SET position = ? WHERE id = ?", (new_pos, step["id"]))
            self._touch(project["id"], row["id"])
        return self.plan(project, row["slug"])

    def _plan_follows_step(self, project, row, force=False):
        if row["status"] == "current":
            return
        self._check_one_current(project, row["id"], force)
        self.conn.execute("UPDATE plans SET status = 'current', started = COALESCE(started, ?), finished = NULL "
                          "WHERE id = ?", (today(), row["id"]))

    def remove_step(self, project, ref, number):
        with self._write():
            row = self._plan_row(project, ref)
            step = self._step_row(row, number)
            self.conn.execute("DELETE FROM steps WHERE id = ?", (step["id"],))
            self.conn.execute("UPDATE steps SET position = position - 1 WHERE plan_id = ? AND position > ?",
                              (row["id"], step["position"]))
            self._touch(project["id"], row["id"])
        return self.plan(project, row["slug"])

    # ---------- links ----------

    def add_link(self, project, ref, label, href):
        """Add a link to a plan, or change the address of the link with that label."""
        label = _text(label, "link label", True)
        href = _text(href, "link address", True)
        with self._write():
            row = self._plan_row(project, ref)
            existing = self._one("SELECT id FROM links WHERE plan_id = ? AND label = ?", (row["id"], label))
            if existing:
                self.conn.execute("UPDATE links SET href = ? WHERE id = ?", (href, existing["id"]))
            else:
                position = (self._one("SELECT MAX(position) FROM links WHERE plan_id = ?", (row["id"],))[0] or 0) + 1
                self.conn.execute("INSERT INTO links (plan_id, position, label, href) VALUES (?, ?, ?, ?)",
                                  (row["id"], position, label, href))
            self._touch(project["id"], row["id"])
        return self.plan(project, row["slug"])

    def remove_link(self, project, ref, label):
        with self._write():
            row = self._plan_row(project, ref)
            if not self.conn.execute("DELETE FROM links WHERE plan_id = ? AND label = ?", (row["id"], label)).rowcount:
                raise PlanError(f"plan {row['slug']!r} has no link {label!r}")
            self._touch(project["id"], row["id"])
        return self.plan(project, row["slug"])

    # ---------- references to git (pull requests, commits, branches) ----------

    def add_ref(self, project, ref, kind, value, step=None, url=None):
        """Note a pull request ("pr", e.g. "15"), commit ("commit", e.g. "3614702") or branch on a plan or step.
        The same reference twice is kept once."""
        kind, value, url = _check_ref(kind, value, url)
        with self._write():
            row = self._plan_row(project, ref)
            step_id = self._step_row(row, step)["id"] if step is not None else None
            same = self._one("SELECT id FROM refs WHERE plan_id = ? AND step_id IS ? AND kind = ? AND value = ?",
                             (row["id"], step_id, kind, value))
            if same:
                if url:
                    self.conn.execute("UPDATE refs SET url = ? WHERE id = ?", (url, same["id"]))
            else:
                self.conn.execute("INSERT INTO refs (plan_id, step_id, kind, value, url, created) VALUES (?, ?, ?, ?, ?, ?)",
                                  (row["id"], step_id, kind, value, url, now()))
            self._touch(project["id"], row["id"])
        return self.plan(project, row["slug"])

    def remove_ref(self, project, ref, kind, value, step=None):
        with self._write():
            row = self._plan_row(project, ref)
            step_id = self._step_row(row, step)["id"] if step is not None else None
            gone = self.conn.execute("DELETE FROM refs WHERE plan_id = ? AND step_id IS ? AND kind = ? AND value = ?",
                                     (row["id"], step_id, kind, value.lstrip("#") if kind == "pr" else value.lower() if kind == "commit" else value)).rowcount
            if not gone:
                raise PlanError(f"no {kind} {value} on {'step ' + str(step) if step is not None else 'plan ' + row['slug']}")
            self._touch(project["id"], row["id"])
        return self.plan(project, row["slug"])

    # ---------- open decisions and things to know ----------

    def _about(self, project, plan_ref, step_number):
        if plan_ref in (None, ""):
            if step_number is not None:
                raise PlanError("a step needs its plan")
            return None, None
        row = self._plan_row(project, plan_ref)
        step = self._step_row(row, step_number) if step_number is not None else None
        return row["id"], step["id"] if step else None

    def _item_dict(self, row, kind):
        item = {"number": row["id"], "title": row["title"], "detail": row["detail"], "created": row["created"],
                "plan": None, "step": None}
        if row["plan_id"]:
            plan = self._one("SELECT slug, title FROM plans WHERE id = ?", (row["plan_id"],))
            item["plan"] = {"id": plan["slug"], "title": plan["title"]} if plan else None
        if row["step_id"]:
            step = self._one("SELECT position, title FROM steps WHERE id = ?", (row["step_id"],))
            item["step"] = {"number": step["position"], "title": step["title"]} if step else None
        if kind == "decision":
            item.update(status=row["status"], answer=row["answer"], decided=row["decided"])
        if kind == "bug":
            files = []
            try:
                files = [f for f in json.loads(row["files"] or "[]") if isinstance(f, str)]
            except ValueError:
                pass
            # Screenshots live in the project's ai-exchange/inbox/, which the user may clear: name the ones that are gone.
            folder = self._one("SELECT path FROM projects WHERE id = ?", (row["project_id"],))
            missing = [f for f in files if not folder or not os.path.isfile(os.path.join(folder["path"], f))]
            questions = [{"number": q["position"], "question": q["question"], "answer": q["answer"], "answered": q["answered"]}
                         for q in self._all("SELECT * FROM bug_questions WHERE bug_id = ? ORDER BY position", (row["id"],))]
            item.update(status=row["status"], fix=row["fix"], fixed=row["fixed"], reported=row["reported"], files=files,
                        organized=row["organized"], new=bool(row["reported"]) and not row["organized"], questions=questions,
                        missing_files=missing, issue=row["issue"], issue_url=row["issue_url"], synced=row["synced"],
                        synced_status=row["synced_status"], synced_state=row["synced_state"], uid=row["uid"],
                        issue_files=[f for f in json.loads(row["issue_files"] or "[]") if isinstance(f, str)])
        return item

    def add_decision(self, project, title, detail=None, plan=None, step=None):
        """A decision that was put off. Returns it (with its number)."""
        title = _text(title, "decision", True)
        with self._write():
            plan_id, step_id = self._about(project, plan, step)
            cur = self.conn.execute("INSERT INTO decisions (id, project_id, plan_id, step_id, title, detail, created) "
                                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                                    (self._next_number("decision", "decisions"), project["id"], plan_id, step_id, title, _text(detail, "detail"), now()))
            self._touch(project["id"])
        return self._item_dict(self._one("SELECT * FROM decisions WHERE id = ?", (cur.lastrowid,)), "decision")

    def decide(self, project, number, answer):
        """Mark an open decision as decided, with what was decided."""
        answer = _text(answer, "answer", True)
        with self._write():
            row = self._one("SELECT * FROM decisions WHERE id = ? AND project_id = ?", (int(number), project["id"]))
            if row is None:
                raise PlanError(f"no decision {number} in {project['name']}")
            self.conn.execute("UPDATE decisions SET status = 'decided', answer = ?, decided = ? WHERE id = ?",
                              (answer, now(), row["id"]))
            self._touch(project["id"])
        return self._item_dict(self._one("SELECT * FROM decisions WHERE id = ?", (row["id"],)), "decision")

    def decisions(self, project, include_decided=False):
        sql = "SELECT * FROM decisions WHERE project_id = ?" + ("" if include_decided else " AND status = 'open'")
        return [self._item_dict(r, "decision") for r in self._all(sql + " ORDER BY id", (project["id"],))]

    def add_note(self, project, title, detail=None, plan=None, step=None):
        """Something the user should know. Returns it (with its number)."""
        title = _text(title, "note", True)
        with self._write():
            plan_id, step_id = self._about(project, plan, step)
            cur = self.conn.execute("INSERT INTO notes (id, project_id, plan_id, step_id, title, detail, created) "
                                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                                    (self._next_number("note", "notes"), project["id"], plan_id, step_id, title, _text(detail, "detail"), now()))
            self._touch(project["id"])
        return self._item_dict(self._one("SELECT * FROM notes WHERE id = ?", (cur.lastrowid,)), "note")

    def add_bug(self, project, title, detail=None, plan=None, step=None, reported=None, files=None):
        """A bug found in the project (open). Returns it (with its number).
        reported: the user's own words when the user reported it (on the plan page); the bug is then "new" until
        an agent has organized it (organize_bug). files: paths of screenshots in the project (ai-exchange/...)."""
        title = _text(title, "bug", True)
        files = [str(f) for f in files or []]
        with self._write():
            plan_id, step_id = self._about(project, plan, step)
            # A number never used before, also not by a deleted bug (its GitHub issue still names it).
            number = self._next_number("bug", "bugs") - 1  # (+1 below)
            cur = self.conn.execute("INSERT INTO bugs (id, project_id, plan_id, step_id, title, detail, created, reported, files, uid) "
                                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                                    (number + 1, project["id"], plan_id, step_id, title, _text(detail, "detail"), now(),
                                     _text(reported, "report"), json.dumps(files) if files else None, new_uid()))
            self._touch(project["id"])
        return self._item_dict(self._one("SELECT * FROM bugs WHERE id = ?", (cur.lastrowid,)), "bug")

    def _bug_row(self, project, number):
        try:
            row = self._one("SELECT * FROM bugs WHERE id = ? AND project_id = ?", (int(number), project["id"]))
        except (TypeError, ValueError):
            row = None
        if row is None:
            raise PlanError(f"no bug {number} in {project['name']}")
        return row

    def fix_bug(self, project, number, fix):
        """Mark a bug as fixed, with what fixed it (a sentence, a pull request, a commit)."""
        fix = _text(fix, "fix", True)
        with self._write():
            row = self._bug_row(project, number)
            self.conn.execute("UPDATE bugs SET status = 'fixed', fix = ?, fixed = ? WHERE id = ?", (fix, now(), row["id"]))
            self._touch(project["id"])
        return self._item_dict(self._one("SELECT * FROM bugs WHERE id = ?", (row["id"],)), "bug")

    def reopen_bug(self, project, number):
        """A fixed bug is back: open again (what fixed it last time is dropped)."""
        with self._write():
            row = self._bug_row(project, number)
            self.conn.execute("UPDATE bugs SET status = 'open', fix = NULL, fixed = NULL WHERE id = ?", (row["id"],))
            self._touch(project["id"])
        return self._item_dict(self._one("SELECT * FROM bugs WHERE id = ?", (row["id"],)), "bug")

    def organize_bug(self, project, number, title=None, detail=None, plan=None, step=None):
        """An agent has tidied a bug up (typos, a clear title and detail; the user's own words stay in "reported").
        Marks it organized now, also when nothing needed changing."""
        with self._write():
            row = self._bug_row(project, number)
            sets = {"organized": now()}
            if title is not None:
                sets["title"] = _text(title, "title", True)
            if detail is not None:
                sets["detail"] = _text(detail, "detail")
            if plan is not None:
                sets["plan_id"], sets["step_id"] = self._about(project, plan, step)
            self.conn.execute(f"UPDATE bugs SET {', '.join(k + ' = ?' for k in sets)} WHERE id = ?", (*sets.values(), row["id"]))
            self._touch(project["id"])
        return self._item_dict(self._one("SELECT * FROM bugs WHERE id = ?", (row["id"],)), "bug")

    def ask_bug(self, project, number, question):
        """An open question about a bug, for the user (which version, which device, the steps to see it...)."""
        question = _text(question, "question", True)
        with self._write():
            row = self._bug_row(project, number)
            position = (self._one("SELECT MAX(position) FROM bug_questions WHERE bug_id = ?", (row["id"],))[0] or 0) + 1
            self.conn.execute("INSERT INTO bug_questions (bug_id, position, question, asked) VALUES (?, ?, ?, ?)",
                              (row["id"], position, question, now()))
            self._touch(project["id"])
        return self._item_dict(self._one("SELECT * FROM bugs WHERE id = ?", (row["id"],)), "bug")

    def answer_bug(self, project, number, question_number, answer):
        """The user's answer to a bug's open question (an empty answer takes it back)."""
        answer = _text(answer, "answer") if answer and str(answer).strip() else None
        with self._write():
            row = self._bug_row(project, number)
            q = self._one("SELECT id FROM bug_questions WHERE bug_id = ? AND position = ?", (row["id"], question_number))
            if q is None:
                raise PlanError(f"bug {number} has no question {question_number}")
            self.conn.execute("UPDATE bug_questions SET answer = ?, answered = ? WHERE id = ?",
                              (answer, now() if answer else None, q["id"]))
            self._touch(project["id"])
        return self._item_dict(self._one("SELECT * FROM bugs WHERE id = ?", (row["id"],)), "bug")

    # ---------- search ----------

    # Ids anyone can type: a plan's id ("new-repo"), a step ("new-repo/3"), "bug-4", "decision-3", "note-5".
    ID_FORM = re.compile(r"^\s*(bug|decision|note)s?\s*[-#:]?\s*#?(\d+)\s*$", re.I)
    STEP_FORM = re.compile(r"^\s*([a-z0-9][a-z0-9-]*)\s*/\s*(\d+)\s*$", re.I)

    def search(self, project, query, limit=50):
        """Everything in the project that matches: an id (exact), else text in titles and texts. Results, best
        first then newest first: {"id", "kind": plan|step|bug|decision|note, "title", "status", "snippet",
        "plan": {id, title}?, "step": number?, "number": n?}."""
        query = (query or "").strip()
        if not query:
            return []
        pid = project["id"]
        out = []

        def snippet(*texts):
            for text in texts:
                if text and query.lower() in text.lower():
                    i = text.lower().index(query.lower())
                    start = max(0, i - 50)
                    return ("…" if start else "") + text[start:i + len(query) + 70].replace("\n", " ") + ("…" if i + len(query) + 70 < len(text) else "")
            return None

        m = self.ID_FORM.match(query)
        if m:
            kind, n = m.group(1).lower(), int(m.group(2))
            table = {"bug": "bugs", "decision": "decisions", "note": "notes"}[kind]
            row = self._one(f"SELECT * FROM {table} WHERE id = ? AND project_id = ?", (n, pid))
            if row:
                item = self._item_dict(row, kind)
                return [{"id": f"{kind}-{n}", "kind": kind, "number": n, "title": item["title"], "status": item.get("status"),
                         "snippet": None, "exact": True}]
            gone = kind == "bug" and self._one("SELECT * FROM deleted_bugs WHERE id = ? AND project_id = ?", (n, pid))
            if gone:
                return [{"id": f"bug-{n}", "kind": "bug", "number": n, "title": gone["title"], "status": "deleted",
                         "deleted": gone["deleted"], "issue": gone["issue"], "issue_url": gone["issue_url"], "snippet": None, "exact": True}]
        m = self.STEP_FORM.match(query)
        if m:
            plan = self._one("SELECT * FROM plans WHERE project_id = ? AND slug = ?", (pid, m.group(1).lower()))
            step = plan and self._one("SELECT * FROM steps WHERE plan_id = ? AND position = ?", (plan["id"], int(m.group(2))))
            if step:
                return [{"id": f"{plan['slug']}/{step['position']}", "kind": "step", "title": step["title"], "status": step["status"],
                         "plan": {"id": plan["slug"], "title": plan["title"]}, "step": step["position"], "snippet": None, "exact": True}]
        plan = self._one("SELECT * FROM plans WHERE project_id = ? AND slug = ?", (pid, query.lower()))
        if plan:
            out.append({"id": plan["slug"], "kind": "plan", "title": plan["title"], "status": plan["status"], "snippet": None, "exact": True})
        else:
            old = self._one("SELECT * FROM plan_ids WHERE project_id = ? AND slug = ?", (pid, query.lower()))
            moved = old and old["plan_id"] and self._one("SELECT * FROM plans WHERE id = ?", (old["plan_id"],))
            if moved:
                out.append({"id": moved["slug"], "kind": "plan", "title": moved["title"], "status": moved["status"],
                            "snippet": f"Its id was {old['slug']} before.", "exact": True})
            elif old:
                return [{"id": old["slug"], "kind": "plan", "title": old["title"] or old["slug"], "status": "removed",
                         "deleted": old["retired"], "snippet": None, "exact": True}]

        like = f"%{query}%"
        for r in self._all("SELECT * FROM plans WHERE project_id = ? AND (title LIKE ? OR summary LIKE ? OR slug LIKE ?) ORDER BY updated DESC",
                           (pid, like, like, like)):
            if not any(o["id"] == r["slug"] for o in out):
                out.append({"id": r["slug"], "kind": "plan", "title": r["title"], "status": r["status"],
                            "snippet": snippet(r["summary"]), "updated": r["updated"]})
        for r in self._all("SELECT s.*, p.slug AS plan_slug, p.title AS plan_title FROM steps s JOIN plans p ON p.id = s.plan_id "
                           "WHERE p.project_id = ? AND (s.title LIKE ? OR s.detail LIKE ? OR s.note LIKE ?) ORDER BY s.updated DESC",
                           (pid, like, like, like)):
            out.append({"id": f"{r['plan_slug']}/{r['position']}", "kind": "step", "title": r["title"], "status": r["status"],
                        "plan": {"id": r["plan_slug"], "title": r["plan_title"]}, "step": r["position"],
                        "snippet": snippet(r["detail"], r["note"]), "updated": r["updated"]})
        for kind, table, fields in (("bug", "bugs", ("title", "detail", "reported", "fix")),
                                    ("decision", "decisions", ("title", "detail", "answer")),
                                    ("note", "notes", ("title", "detail"))):
            where = " OR ".join(f"{f} LIKE ?" for f in fields)
            for r in self._all(f"SELECT * FROM {table} WHERE project_id = ? AND ({where}) ORDER BY id DESC", (pid, *[like] * len(fields))):
                item = self._item_dict(r, kind)
                out.append({"id": f"{kind}-{r['id']}", "kind": kind, "number": r["id"], "title": r["title"], "status": item.get("status"),
                            "plan": item.get("plan"), "snippet": snippet(*[r[f] for f in fields[1:]]), "updated": r["created"]})
        if kind_questions := self._all("SELECT q.question, q.answer, b.id, b.title, b.status FROM bug_questions q JOIN bugs b ON b.id = q.bug_id "
                                       "WHERE b.project_id = ? AND (q.question LIKE ? OR q.answer LIKE ?)", (pid, like, like)):
            for r in kind_questions:
                if not any(o["id"] == f"bug-{r['id']}" for o in out):
                    out.append({"id": f"bug-{r['id']}", "kind": "bug", "number": r["id"], "title": r["title"], "status": r["status"],
                                "snippet": snippet(r["question"], r["answer"])})
        exact = [o for o in out if o.get("exact")]
        # Plans first (they matter most), then bugs, decisions and things to know, steps last; newest first in each.
        order = {"plan": 0, "bug": 1, "decision": 2, "note": 3, "step": 4}
        rest = sorted((o for o in out if not o.get("exact")), key=lambda o: str(o.get("updated") or ""), reverse=True)
        rest.sort(key=lambda o: order.get(o["kind"], 9))
        return (exact + rest)[:limit]

    def link_bug_issue(self, project, number, issue, url, status, state):
        """A bug and its GitHub issue after a sync: the issue's number and address, and both states as they are now
        (the next sync compares with them to see which side changed)."""
        with self._write():
            row = self._bug_row(project, number)
            self.conn.execute("UPDATE bugs SET issue = ?, issue_url = ?, synced_status = ?, synced_state = ?, synced = ? WHERE id = ?",
                              (int(issue), url, status, state, now(), row["id"]))

    def delete_bug(self, project, number):
        """Delete a bug (its questions go with it). Its GitHub issue, if it has one, stays on GitHub: the number,
        title and issue are kept, so a sync neither brings it back nor gives its number to another bug.
        Returns the bug as it was."""
        with self._write():
            row = self._bug_row(project, number)
            bug = self._item_dict(row, "bug")
            self.conn.execute("INSERT INTO deleted_bugs (id, project_id, title, issue, issue_url, deleted, uid) "
                              "VALUES (?, ?, ?, ?, ?, ?, ?)",
                              (row["id"], project["id"], row["title"], row["issue"], row["issue_url"], now(), row["uid"]))
            self.conn.execute("DELETE FROM bugs WHERE id = ?", (row["id"],))
            self._touch(project["id"])
        return bug

    def deleted_bugs(self, project):
        """Bugs deleted in this project: {number, title, issue, issue_url, deleted, uid}."""
        return [{"number": r["id"], "title": r["title"], "issue": r["issue"], "issue_url": r["issue_url"],
                 "deleted": r["deleted"], "uid": r["uid"]}
                for r in self._all("SELECT * FROM deleted_bugs WHERE project_id = ? ORDER BY id", (project["id"],))]

    def set_bug_issue_files(self, project, number, files):
        """The bug's screenshots that are already uploaded to its GitHub issue (so a sync uploads each one once)."""
        with self._write():
            row = self._bug_row(project, number)
            self.conn.execute("UPDATE bugs SET issue_files = ? WHERE id = ?", (json.dumps(sorted(set(files))), row["id"]))

    def bugs(self, project, include_fixed=False):
        """Open bugs, newest first; with include_fixed also the fixed ones (newest fix first, after the open ones)."""
        sql = ("SELECT * FROM bugs WHERE project_id = ?" + ("" if include_fixed else " AND status = 'open'") +
               " ORDER BY CASE status WHEN 'open' THEN 0 ELSE 1 END, CASE status WHEN 'open' THEN id END DESC, fixed DESC, id DESC")
        return [self._item_dict(r, "bug") for r in self._all(sql, (project["id"],))]

    def bugs_page(self, project, open_limit=20, fixed_limit=10, extra=None):
        """A page of bugs for the plan page: the newest open ones and the latest fixed ones, the totals, the time
        of the latest "organized" (for the red dot), and bug number `extra` if it isn't on the page."""
        pid = project["id"]
        open_rows = self._all("SELECT * FROM bugs WHERE project_id = ? AND status = 'open' ORDER BY id DESC LIMIT ?", (pid, open_limit))
        fixed_rows = self._all("SELECT * FROM bugs WHERE project_id = ? AND status = 'fixed' ORDER BY fixed DESC, id DESC LIMIT ?",
                               (pid, fixed_limit))
        bugs = [self._item_dict(r, "bug") for r in open_rows + fixed_rows]
        if extra is not None and not any(b["number"] == extra for b in bugs):
            row = self._one("SELECT * FROM bugs WHERE project_id = ? AND id = ?", (pid, extra))
            if row:
                bugs.append(dict(self._item_dict(row, "bug"), extra=True))
        counts = self._one("SELECT SUM(status = 'open'), SUM(status = 'fixed'), MAX(organized) FROM bugs WHERE project_id = ?", (pid,))
        return {"bugs": bugs, "bugs_open_total": counts[0] or 0, "bugs_fixed_total": counts[1] or 0, "bugs_organized": counts[2]}

    def decisions_page(self, project, open_limit=20, decided_limit=10, extra=None):
        """A page of decisions for the plan page: the newest open ones, the latest decided ones, the totals, and
        decision number `extra` if it isn't on the page."""
        pid = project["id"]
        rows = (self._all("SELECT * FROM decisions WHERE project_id = ? AND status = 'open' ORDER BY id DESC LIMIT ?", (pid, open_limit)) +
                self._all("SELECT * FROM decisions WHERE project_id = ? AND status = 'decided' ORDER BY decided DESC, id DESC LIMIT ?",
                          (pid, decided_limit)))
        items = [self._item_dict(r, "decision") for r in rows]
        if extra is not None and not any(d["number"] == extra for d in items):
            row = self._one("SELECT * FROM decisions WHERE project_id = ? AND id = ?", (pid, extra))
            if row:
                items.append(dict(self._item_dict(row, "decision"), extra=True))
        counts = self._one("SELECT SUM(status = 'open'), SUM(status = 'decided') FROM decisions WHERE project_id = ?", (pid,))
        return {"decisions": items, "decisions_open_total": counts[0] or 0, "decisions_decided_total": counts[1] or 0}

    def notes_page(self, project, limit=20, extra=None):
        """A page of things to know (newest first), the total, and note number `extra` if it isn't on the page."""
        pid = project["id"]
        items = [self._item_dict(r, "note") for r in self._all("SELECT * FROM notes WHERE project_id = ? ORDER BY id DESC LIMIT ?", (pid, limit))]
        if extra is not None and not any(n["number"] == extra for n in items):
            row = self._one("SELECT * FROM notes WHERE project_id = ? AND id = ?", (pid, extra))
            if row:
                items.append(dict(self._item_dict(row, "note"), extra=True))
        total = self._one("SELECT COUNT(*) FROM notes WHERE project_id = ?", (pid,))[0]
        return {"notes": items, "notes_total": total}

    def notes(self, project):
        return [self._item_dict(r, "note") for r in self._all("SELECT * FROM notes WHERE project_id = ? ORDER BY id DESC",
                                                              (project["id"],))]

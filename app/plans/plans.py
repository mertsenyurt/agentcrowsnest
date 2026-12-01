#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Mert Şenyurt
# SPDX-License-Identifier: Apache-2.0
"""plans: read and change the plans of a project (the plan page's data), for agents and people.

    ~/.local/bin/agentcrowsnest plans                            where the work stands (the plan in progress)
    plans list [--all]                                           all plans (finished ones: the last 10, or --all)
    plans show [PLAN]                                            one plan with its steps, details, notes and links
    plans add-plan "Title" [--id ID] [--summary S] [--status future|current|done] [--step "Title"]...
                       [--first | --after PLAN] [--steps-later]  a new plan (future by default, at the end)
    plans add-plan --from FILE|-                                 a new plan from JSON (format below)
    plans set-plan [PLAN] [--title T] [--summary S] [--status S] [--started D] [--finished D] [--id NEW]
                       [--first | --after PLAN]                  change a plan
    plans remove-plan PLAN                                       remove a plan that isn't finished
    plans add-step [PLAN] "Title" [--detail D] [--status S] [--at N]
    plans set-step [PLAN] N [--title T] [--status S] [--detail D] [--note N]
    plans start-step [PLAN] N                                    the same as set-step N --status current
    plans finish-step [PLAN] N [--note N] [--pr N] [--commit ID]      the same as set-step N --status done
    plans remove-step [PLAN] N
    plans add-link [PLAN] "Label" URL                            (the same label again changes its address)
    plans remove-link [PLAN] "Label"
    plans add-ref [PLAN] pr|commit|branch VALUE [--step N] [--url URL]      a pull request, commit or branch
    plans remove-ref [PLAN] pr|commit|branch VALUE [--step N]
    plans add-decision "Question" [--detail D] [--plan PLAN [--step N]]       a decision that was put off
    plans decide N "What was decided"
    plans decisions [--all]                                      open decisions (--all: decided ones too)
    plans add-note "Text" [--detail D] [--plan PLAN [--step N]]               a thing the user should know
    plans notes                                                  things to know
    plans add-bug "Title" [--detail D] [--plan PLAN [--step N]]               a bug found in the project
    plans fix-bug N "What fixed it"                              (e.g. "Off-by-one in the week view, PR #14")
    plans reopen-bug N                                           a fixed bug is back
    plans bugs [--all | --new]                                   open bugs (--all: fixed ones too; --new: reported by
                                                                 the user and not organized yet)
    plans tidy-bug N [--title T] [--detail D] [--plan PLAN [--step N]]      a bug is organized (typos fixed, clear
                                                                 title and detail); the user's own words stay
    plans ask-bug N "Question"                                   an open question about a bug, for the user
    plans answer-bug N Q "Answer"                                the user's answer to question Q of bug N
    plans delete-bug N                                           delete a bug (its GitHub issue, if any, stays)
    plans search "text or id"                                    find plans, steps, bugs, decisions and things to know;
                                                                 answers with ids the user can type into the plan page's
                                                                 search: plan-id, plan-id/3 (a step), bug-4, decision-3, note-5

PLAN is a plan's id (e.g. "plans-db"); left out, it means the plan in progress. Every command takes
--project FOLDER (default: the project of the current folder) and --json (machine-readable output).
Data: one database for all projects, the only copy (see store.py). Exit status 1 with a message when something
is wrong.

JSON for add-plan --from (only "title" is needed; status: future|current|done, steps: null = not planned yet):
    {"id": "search", "title": "Search", "summary": "…", "status": "done", "started": "2026-10-05",
     "finished": "2026-10-20", "links": [{"label": "Design", "href": "https://…"}], "refs": [{"kind": "pr", "value": "8"}],
     "steps": [{"title": "Index", "status": "done", "detail": "…", "note": "…", "refs": [{"kind": "commit", "value": "3614702"}]}]}
"""
import argparse
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "hooks"))
import store  # noqa: E402
from store import PlanError  # noqa: E402

MARK = {"done": "✓", "current": "→", "todo": "·"}
PLAN_WORD = {"done": "finished", "current": "in progress", "future": "planned"}


def project_folder(given):
    if given:
        path = os.path.realpath(given)
        if not os.path.isdir(path):
            raise PlanError(f"{given}: no such folder")
        return path
    env = os.environ.get("CLAUDE_PROJECT_DIR")
    if env and os.path.isdir(env):
        return os.path.realpath(env)
    try:
        import agentprocs
        path = agentprocs.project_root(os.path.realpath(os.getcwd()))
    except ImportError:
        path = os.path.realpath(os.getcwd())
    if path in (os.path.realpath(str(Path.home())), "/"):
        raise PlanError("this isn't a project folder (it's your home folder or /); cd into a project or use --project")
    return path


# ---------- output ----------

def refs_text(refs):
    words = {"pr": lambda v: f"PR #{v}", "commit": lambda v: f"commit {v}", "branch": lambda v: f"branch {v}"}
    return ", ".join(words[r["kind"]](r["value"]) for r in refs or [])


def step_line(step, details=False):
    line = f"  {MARK.get(step['status'], '·')} {step['number']}. {step['title']}"
    if details and step.get("refs"):
        line += f"  ({refs_text(step['refs'])})"
    if details:
        if step.get("detail"):
            line += f"\n       {step['detail']}"
        if step.get("note"):
            line += f"\n       Note: {step['note']}"
    return line


def progress(plan):
    steps = plan.get("steps")
    if steps is None:
        return "steps not planned yet"
    if not steps:
        return "no steps"
    done = sum(1 for s in steps if s["status"] == "done")
    return f"{done} of {len(steps)} steps done"


def plan_head(plan):
    dates = []
    if plan.get("started"):
        dates.append(f"started {plan['started']}")
    if plan.get("finished"):
        dates.append(f"finished {plan['finished']}")
    extra = (" · " + ", ".join(dates)) if dates else ""
    return f"{plan['title']} [{plan['id']}] · {PLAN_WORD[plan['status']]} · {progress(plan)}{extra}"


def show_plan(plan, details=True):
    out = [plan_head(plan)]
    if details and plan.get("summary"):
        out.append(f"  {plan['summary']}")
    for step in plan.get("steps") or []:
        out.append(step_line(step, details))
    if details:
        for link in plan.get("links") or []:
            out.append(f"  Link: {link['label']} <{link['href']}>")
        if plan.get("refs"):
            out.append(f"  Git: {refs_text(plan['refs'])}")
    return "\n".join(out)


def item_line(item, kind):
    about = ""
    if item.get("plan"):
        about = f" (plan {item['plan']['id']}" + (f", step {item['step']['number']}" if item.get("step") else "") + ")"
    line = f"  #{item['number']} {item['title']}{about}"
    if item.get("detail"):
        line += f"\n       {item['detail']}"
    if kind == "decision" and item.get("status") == "decided":
        line += f"\n       Decided: {item['answer']}"
    if kind == "bug":
        if item.get("new"):
            line = line.replace(f"#{item['number']} ", f"#{item['number']} [new, from the user] ", 1)
        if item.get("reported") and (item.get("new") or item["reported"].strip() != (item.get("title") or "").strip()):
            line += "\n       The user wrote: " + item["reported"].replace("\n", "\n       ")
        for f in item.get("files") or []:
            line += f"\n       Screenshot: {f}" + (" (deleted)" if f in (item.get("missing_files") or []) else "")
        for q in item.get("questions") or []:
            line += f"\n       Question {q['number']}: {q['question']} " + (f"Answer: {q['answer']}" if q.get("answer") else "(no answer yet)")
        if item.get("status") == "fixed":
            line += f"\n       Fixed {str(item.get('fixed') or '')[:10]}: {item['fix']}"
    return line


def emit(args, data, text):
    if args.json:
        print(json.dumps(data, indent=2, ensure_ascii=False))
    elif text:
        print(text)


# ---------- commands ----------

def cmd_status(db, project, args):
    summary = db.summary(project)
    decisions = db.decisions(project)
    notes = db.notes(project)
    bugs = db.bugs(project)
    data = {"project": project["name"], "path": project["path"], "current": summary,
            "open_decisions": len(decisions), "notes": len(notes), "open_bugs": len(bugs)}
    if summary is None:
        listing = db.plans(project, done_limit=0)
        upcoming = [p for p in listing["plans"] if p["status"] == "future"]
        text = f"{project['name']}: no plan is in progress."
        if upcoming:
            text += " Planned next: " + ", ".join(f"{p['title']} [{p['id']}]" for p in upcoming[:3]) + "."
    else:
        text = f"{project['name']} · " + show_plan(db.plan(project, summary["plan"]), details=False)
    if decisions:
        text += f"\nOpen decisions: {len(decisions)} (plans decisions)"
    if notes:
        text += f"\nThings to know: {len(notes)} (plans notes)"
    if bugs:
        text += f"\nOpen bugs: {len(bugs)} (plans bugs)"
    new = [b for b in bugs if b.get("new")]
    data["new_bugs"] = len(new)
    if new:
        text += "\n" + NEW_BUGS.format(n=len(new), s="s" if len(new) != 1 else "")
    emit(args, data, text)


# Shown after the status and after every change while the user has reported bugs that no agent has organized yet.
NEW_BUGS = ("New bug{s} from the user: {n}. Organize them now: fix typos, write a clear title and detail with the same "
            "meaning (plans tidy-bug N --title … --detail …), and add open questions for what's missing "
            "(plans ask-bug N \"…\"). See them with: plans bugs --new")


def cmd_list(db, project, args):
    listing = db.plans(project, done_limit=None if args.all else 10)
    lines = [f"Plans of {project['name']}:"] if listing["plans"] else [f"{project['name']} has no plans yet."]
    lines += ["  " + plan_head(p) for p in listing["plans"]]
    if listing["done_more"]:
        lines.append(f"  … {listing['done_total'] - 10} older finished plans (plans list --all)")
    emit(args, listing, "\n".join(lines))


def cmd_show(db, project, args):
    plan = db.plan(project, args.plan)
    emit(args, plan, show_plan(plan))


def read_json_arg(source):
    try:
        text = sys.stdin.read() if source == "-" else Path(source).read_text()
        return json.loads(text)
    except OSError as e:
        raise PlanError(f"can't read {source}: {e.strerror}") from None
    except ValueError as e:
        raise PlanError(f"not valid JSON: {e}") from None


def cmd_add_plan(db, project, args):
    if args.json_file:
        data = read_json_arg(args.json_file)
    else:
        if not args.title:
            raise PlanError("give the plan a title (or --from FILE)")
        data = {"title": args.title, "id": args.id, "summary": args.summary, "status": args.status,
                "steps": None if args.steps_later else [{"title": t} for t in args.step]}
    plan = db.add_plan(project, data, after="first" if args.first else args.after, force=args.force)
    emit(args, plan, "Added: " + show_plan(plan, details=False))


def cmd_set_plan(db, project, args):
    changes = {k: getattr(args, k) for k in ("title", "summary", "status", "started", "finished") if getattr(args, k) is not None}
    if args.new_id:
        changes["id"] = args.new_id
    if args.first:
        changes["after"] = "first"
    elif args.after:
        changes["after"] = args.after
    if not changes:
        raise PlanError("nothing to change (see plans --help)")
    plan = db.update_plan(project, args.plan, changes, force=args.force)
    text = "Changed: " + show_plan(plan, details=False)
    open_steps = [str(s["number"]) for s in plan.get("steps") or [] if s["status"] != "done"]
    if plan["status"] == "done" and open_steps:
        text += f"\nNote: step(s) {', '.join(open_steps)} aren't marked done. If they are: plans finish-step {plan['id']} N"
    emit(args, plan, text)


def cmd_remove_plan(db, project, args):
    slug = db.remove_plan(project, args.plan)
    emit(args, {"removed": slug}, f"Removed plan {slug}.")


def split_plan_number(values, what):
    """[PLAN] N -> (plan or None, N)."""
    if len(values) == 1:
        return None, values[0]
    if len(values) == 2:
        return values[0], values[1]
    raise PlanError(f"{what}: give [PLAN] STEP-NUMBER")


def after_step_change(plan):
    text = show_plan(plan, details=False)
    steps = plan.get("steps") or []
    if steps and plan["status"] != "done" and all(s["status"] == "done" for s in steps):
        text += "\nAll steps are done. When the work is merged: plans set-plan " + plan["id"] + " --status done"
    return text


def cmd_add_step(db, project, args):
    plan_ref, title = (None, args.values[0]) if len(args.values) == 1 else (args.values[0], args.values[1])
    if len(args.values) > 2:
        raise PlanError("add-step: give [PLAN] \"Title\" (put the title in quotes)")
    step = {"title": title, "detail": args.detail, "status": args.status, "note": args.note}
    plan = db.add_step(project, plan_ref, step, at=args.at)
    emit(args, plan, after_step_change(plan))


def cmd_set_step(db, project, args, status=None):
    plan_ref, number = split_plan_number(args.values, args.command)
    changes = {k: getattr(args, k, None) for k in ("title", "detail", "note")}
    changes = {k: v for k, v in changes.items() if v is not None}
    status = status or getattr(args, "status", None)
    if status:
        changes["status"] = status
    if not changes:
        raise PlanError("nothing to change (see plans --help)")
    plan = db.update_step(project, plan_ref, number, changes, force=getattr(args, "force", False))
    for kind in ("pr", "commit"):
        if getattr(args, kind, None):
            plan = db.add_ref(project, plan["id"], kind, getattr(args, kind), int(number))
    emit(args, plan, after_step_change(plan))


def cmd_remove_step(db, project, args):
    plan_ref, number = split_plan_number(args.values, "remove-step")
    plan = db.remove_step(project, plan_ref, number)
    emit(args, plan, show_plan(plan, details=False))


def cmd_add_link(db, project, args):
    if len(args.values) == 2:
        plan_ref, (label, href) = None, args.values
    elif len(args.values) == 3:
        plan_ref, label, href = args.values
    else:
        raise PlanError("add-link: give [PLAN] \"Label\" URL")
    plan = db.add_link(project, plan_ref, label, href)
    emit(args, plan, show_plan(plan))


def cmd_remove_link(db, project, args):
    plan_ref, label = (None, args.values[0]) if len(args.values) == 1 else (args.values[0], args.values[1])
    plan = db.remove_link(project, plan_ref, label)
    emit(args, plan, show_plan(plan))


def cmd_add_decision(db, project, args):
    item = db.add_decision(project, args.text, args.detail, args.plan, args.step)
    emit(args, item, "Open decision added:\n" + item_line(item, "decision"))


def cmd_decide(db, project, args):
    item = db.decide(project, args.number, args.answer)
    emit(args, item, "Decided:\n" + item_line(item, "decision"))


def cmd_decisions(db, project, args):
    items = db.decisions(project, include_decided=args.all)
    text = (f"{'Decisions' if args.all else 'Open decisions'} in {project['name']}:\n" +
            "\n".join(item_line(i, "decision") for i in items)) if items else f"No open decisions in {project['name']}."
    emit(args, items, text)


def cmd_add_note(db, project, args):
    item = db.add_note(project, args.text, args.detail, args.plan, args.step)
    emit(args, item, "Added to the things to know:\n" + item_line(item, "note"))


def cmd_add_bug(db, project, args):
    item = db.add_bug(project, args.text, args.detail, args.plan, args.step)
    emit(args, item, "Bug added:\n" + item_line(item, "bug"))


def cmd_fix_bug(db, project, args):
    item = db.fix_bug(project, args.number, args.fix)
    emit(args, item, "Fixed:\n" + item_line(item, "bug"))


def cmd_reopen_bug(db, project, args):
    item = db.reopen_bug(project, args.number)
    emit(args, item, "Open again:\n" + item_line(item, "bug"))


def cmd_bugs(db, project, args):
    items = db.bugs(project, include_fixed=args.all)
    if args.new:
        items = [i for i in items if i.get("new")]
        emit(args, items, (f"New bugs from the user in {project['name']}:\n" + "\n".join(item_line(i, "bug") for i in items))
             if items else f"No new bugs from the user in {project['name']}.")
        return
    text = (f"{'Bugs' if args.all else 'Open bugs'} in {project['name']}:\n" +
            "\n".join(item_line(i, "bug") for i in items)) if items else \
        f"No {'' if args.all else 'open '}bugs in {project['name']}."
    emit(args, items, text)


def cmd_tidy_bug(db, project, args):
    item = db.organize_bug(project, args.number, args.title, args.detail, args.plan, args.step)
    emit(args, item, "Organized:\n" + item_line(item, "bug"))


def cmd_ask_bug(db, project, args):
    item = db.ask_bug(project, args.number, args.question)
    emit(args, item, "Question added:\n" + item_line(item, "bug"))


def cmd_answer_bug(db, project, args):
    item = db.answer_bug(project, args.number, args.question, args.answer)
    emit(args, item, "Answer saved:\n" + item_line(item, "bug"))


def cmd_delete_bug(db, project, args):
    item = db.delete_bug(project, args.number)
    text = f"Deleted bug #{item['number']} {item['title']}."
    if item.get("issue"):
        text += f"\nIts GitHub issue #{item['issue']} stays on GitHub: {item.get('issue_url') or ''} (close it there if it's done)."
    emit(args, item, text)


def cmd_search(db, project, args):
    results = db.search(project, args.query)
    if not results:
        return emit(args, results, f"Nothing in {project['name']} matches {args.query!r}.")
    kinds = {"plan": "plan", "step": "step", "bug": "bug", "decision": "open decision", "note": "thing to know"}
    lines = [f"Found in {project['name']} (ids for the search on the plan page):"]
    for r in results:
        where = f" (in {r['plan']['id']})" if r.get("plan") and r["kind"] != "step" else (f" (step of {r['plan']['title']})" if r["kind"] == "step" else "")
        status = f", {r['status']}" if r.get("status") else ""
        lines.append(f"  {r['id']:<22} {kinds[r['kind']]}{status}: {r['title']}{where}")
        if r.get("status") == "deleted":
            lines.append(f"  {'':<22} deleted {str(r.get('deleted'))[:10]}" + (f"; its GitHub issue stays: {r['issue_url']}" if r.get("issue_url") else ""))
        if r.get("snippet"):
            lines.append(f"  {'':<22} … {r['snippet'].strip('…')} …")
    emit(args, results, "\n".join(lines))


def cmd_notes(db, project, args):
    items = db.notes(project)
    text = (f"Things to know in {project['name']}:\n" + "\n".join(item_line(i, "note") for i in items)) if items \
        else f"No things to know in {project['name']}."
    emit(args, items, text)


def cmd_add_ref(db, project, args):
    plan_ref, kind, value = (None, *args.values) if len(args.values) == 2 else args.values if len(args.values) == 3 else (None, None, None)
    if kind is None:
        raise PlanError("add-ref: give [PLAN] pr|commit|branch VALUE")
    plan = db.add_ref(project, plan_ref, kind, value, args.step, args.url)
    emit(args, plan, show_plan(plan))


def cmd_remove_ref(db, project, args):
    plan_ref, kind, value = (None, *args.values) if len(args.values) == 2 else args.values if len(args.values) == 3 else (None, None, None)
    if kind is None:
        raise PlanError("remove-ref: give [PLAN] pr|commit|branch VALUE")
    plan = db.remove_ref(project, plan_ref, kind, value, args.step)
    emit(args, plan, show_plan(plan))


# ---------- arguments ----------

def parser(prog="plans.py"):
    def common_options(default):
        # The same options before and after the command name; after it, an option left out must not
        # overwrite the one given before it (hence SUPPRESS as the subcommands' default).
        p = argparse.ArgumentParser(add_help=False)
        p.add_argument("--project", default=default, help="the project folder (default: the project of the current folder)")
        p.add_argument("--json", action="store_true", default=default if default is argparse.SUPPRESS else False,
                       help="machine-readable output")
        p.add_argument("--db", default=default, help=argparse.SUPPRESS)  # another database file (tests)
        return p

    common = common_options(argparse.SUPPRESS)
    top = argparse.ArgumentParser(prog=prog, parents=[common_options(None)], description=__doc__.split("\n")[0],
                                  formatter_class=argparse.RawDescriptionHelpFormatter,
                                  epilog="\n".join(__doc__.split("\n")[2:]))
    sub = top.add_subparsers(dest="command")

    def add(name, func, help_text):
        p = sub.add_parser(name, parents=[common], help=help_text)
        p.set_defaults(func=func)
        return p

    add("status", cmd_status, "where the work stands (the default)")
    add("list", cmd_list, "all plans").add_argument("--all", action="store_true", help="every finished plan, not just the last 10")
    add("show", cmd_show, "one plan with its steps").add_argument("plan", nargs="?")

    p = add("add-plan", cmd_add_plan, "a new plan")
    p.add_argument("title", nargs="?")
    p.add_argument("--id")
    p.add_argument("--summary")
    p.add_argument("--status", choices=store.PLAN_STATUS)
    p.add_argument("--step", action="append", default=[], help="a step title (repeat for more steps)")
    p.add_argument("--steps-later", action="store_true", help="the steps aren't planned yet")
    p.add_argument("--from", dest="json_file", metavar="FILE", help="the plan as JSON (FILE, or - for stdin)")
    p.add_argument("--first", action="store_true")
    p.add_argument("--after", metavar="PLAN")
    p.add_argument("--force", action="store_true", help="set the plan in progress back to future")

    p = add("set-plan", cmd_set_plan, "change a plan")
    p.add_argument("plan", nargs="?")
    p.add_argument("--title")
    p.add_argument("--summary")
    p.add_argument("--status", choices=store.PLAN_STATUS)
    p.add_argument("--started")
    p.add_argument("--finished")
    p.add_argument("--id", dest="new_id", metavar="NEW_ID")
    p.add_argument("--first", action="store_true")
    p.add_argument("--after", metavar="PLAN")
    p.add_argument("--force", action="store_true")

    add("remove-plan", cmd_remove_plan, "remove a plan that isn't finished").add_argument("plan")

    p = add("add-step", cmd_add_step, "add a step")
    p.add_argument("values", nargs="+", metavar="[PLAN] TITLE")
    p.add_argument("--detail")
    p.add_argument("--status", choices=store.STEP_STATUS)
    p.add_argument("--note")
    p.add_argument("--at", type=int, metavar="N")

    p = add("set-step", cmd_set_step, "change a step")
    p.add_argument("values", nargs="+", metavar="[PLAN] N")
    p.add_argument("--title")
    p.add_argument("--status", choices=store.STEP_STATUS)
    p.add_argument("--detail")
    p.add_argument("--note")
    p.add_argument("--force", action="store_true")

    p = add("start-step", lambda db, pr, a: cmd_set_step(db, pr, a, "current"), "a step starts")
    p.add_argument("values", nargs="+", metavar="[PLAN] N")
    p.add_argument("--force", action="store_true")
    p = add("finish-step", lambda db, pr, a: cmd_set_step(db, pr, a, "done"), "a step is done")
    p.add_argument("values", nargs="+", metavar="[PLAN] N")
    p.add_argument("--note")
    p.add_argument("--pr", metavar="N", help="the pull request with this step's work")
    p.add_argument("--commit", metavar="ID", help="the commit with this step's work")

    add("remove-step", cmd_remove_step, "remove a step").add_argument("values", nargs="+", metavar="[PLAN] N")
    add("add-link", cmd_add_link, "add a link to a plan").add_argument("values", nargs="+", metavar="[PLAN] LABEL URL")
    add("remove-link", cmd_remove_link, "remove a link").add_argument("values", nargs="+", metavar="[PLAN] LABEL")
    for name, func, what in (("add-ref", cmd_add_ref, "note a pull request, commit or branch"),
                             ("remove-ref", cmd_remove_ref, "remove a reference")):
        p = add(name, func, what)
        p.add_argument("values", nargs="+", metavar="[PLAN] KIND VALUE")
        p.add_argument("--step", type=int)
        if name == "add-ref":
            p.add_argument("--url")

    for name, func, what in (("add-decision", cmd_add_decision, "a decision that was put off"),
                             ("add-note", cmd_add_note, "a thing the user should know (shown under Things to know)"),
                             ("add-bug", cmd_add_bug, "a bug found in the project (shown under Bugs)")):
        p = add(name, func, what)
        p.add_argument("text")
        p.add_argument("--detail")
        p.add_argument("--plan")
        p.add_argument("--step", type=int)
    p = add("decide", cmd_decide, "mark a decision as decided")
    p.add_argument("number", type=int)
    p.add_argument("answer")
    add("decisions", cmd_decisions, "open decisions").add_argument("--all", action="store_true")
    add("notes", cmd_notes, "things the user should know")
    p = add("fix-bug", cmd_fix_bug, "mark a bug as fixed")
    p.add_argument("number", type=int)
    p.add_argument("fix")
    add("reopen-bug", cmd_reopen_bug, "a fixed bug is back").add_argument("number", type=int)
    p = add("bugs", cmd_bugs, "open bugs")
    which = p.add_mutually_exclusive_group()
    which.add_argument("--all", action="store_true")
    which.add_argument("--new", action="store_true")
    p = add("tidy-bug", cmd_tidy_bug, "a bug is organized (typos fixed, clear title and detail)")
    p.add_argument("number", type=int)
    p.add_argument("--title")
    p.add_argument("--detail")
    p.add_argument("--plan")
    p.add_argument("--step", type=int)
    p = add("ask-bug", cmd_ask_bug, "an open question about a bug, for the user")
    p.add_argument("number", type=int)
    p.add_argument("question")
    add("search", cmd_search, "find anything by text or id").add_argument("query")
    add("delete-bug", cmd_delete_bug, "delete a bug (its GitHub issue stays)").add_argument("number", type=int)
    p = add("answer-bug", cmd_answer_bug, "the user's answer to a bug's question")
    p.add_argument("number", type=int)
    p.add_argument("question", type=int)
    p.add_argument("answer")
    return top


READ_ONLY = (cmd_status, cmd_list, cmd_show, cmd_decisions, cmd_notes, cmd_bugs, cmd_search)


def main(argv=None, prog="plans.py"):
    args = parser(prog).parse_args(argv)
    if not getattr(args, "func", None):
        args.func = cmd_status
    try:
        with store.Store(args.db) as db:
            project = db.project(project_folder(args.project))
            args.func(db, project, args)
            # While updating plans, the agent hears about bugs the user reported that nobody has organized yet.
            if args.func not in READ_ONLY and not args.json:
                new = [b for b in db.bugs(project) if b.get("new")]
                if new:
                    print(NEW_BUGS.format(n=len(new), s="s" if len(new) != 1 else ""))
    except PlanError as e:
        print(f"plans: {e}", file=sys.stderr)
        return 1
    except Exception as e:  # e.g. a locked or broken database file
        print(f"plans: {type(e).__name__}: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

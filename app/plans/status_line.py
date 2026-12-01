# SPDX-FileCopyrightText: 2026 Mert Şenyurt
# SPDX-License-Identifier: Apache-2.0
"""The one line that shows the user where a project's plans stand, e.g.

    Plan in progress: “Open decisions and things to know”, step 2 of 3 next: Pages on the plan page · 2 open decisions

Used at session start by ../hooks/agent-status.py, as the hook's systemMessage: Claude Code shows it when the
session opens, Codex with the first prompt (Codex runs its session-start hook only then; a line printed in the
terminal before Codex starts doesn't help, Codex clears it).
"""
import store


def user_line(project):
    """The line for this project folder, or None when there's nothing to say (no plan in progress, no open
    decisions, no things to know, or a project the database doesn't know)."""
    with store.Store() as db:
        found = db.project(project, create=False)
        if found is None:
            return None
        summary = db.summary(found)
        decisions = len(db.decisions(found))
        notes = len(db.notes(found))
    parts = []
    if summary:
        text = f"Plan in progress: “{summary['title']}”"
        step = summary["step"]
        if summary["steps"] is None:
            text += ", steps not planned yet"
        elif step:
            state = "next" if summary["step_is_next"] else "in progress"
            text += f", step {step['position']} of {summary['steps']} {state}: {step['title']}"
        else:
            text += ", all steps done"
        parts.append(text)
    if decisions:
        parts.append(f"{decisions} open decision{'s' if decisions != 1 else ''}")
    if notes:
        parts.append(f"{notes} thing{'s' if notes != 1 else ''} to know")
    return " · ".join(parts) or None

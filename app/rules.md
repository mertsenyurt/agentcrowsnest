# ai-exchange folder and plans

These rules come from Agentcrowsnest (installed in `~/.local/share/agentcrowsnest`). They apply to every project, for every agent that reads them (Claude Code, Codex CLI, GitHub Copilot CLI); "you" is the agent.

## `ai-exchange/` folder

- Every project has an `ai-exchange/` folder in its root (where the agent starts). A SessionStart hook (`agentcrowsnest folder-hook`) creates it when missing; if it is still missing, create it.
- It is where the user and the agents swap files and folders: screenshots and files the user points you to, and files you make for the user (reports, exports, test results).
- Files the user drops onto a project on the Agentcrowsnest overview (http://localhost:47800) land in `ai-exchange/inbox/`. When the user mentions a screenshot or files they dropped, added or sent, look in `ai-exchange/inbox/` and in the rest of `ai-exchange/` (the user may save there directly), newest first.
- Whether it is in git is the **project's choice**: follow the project's `.gitignore`. If it is ignored there, never force its files in (`git add -f`). If it isn't ignored and the repo is public or shared, recommend once that the user adds `ai-exchange/` to `.gitignore`, because the folder can hold private screenshots and files; change `.gitignore` only when the user agrees.
- It holds information for the user and the agents only. **The project must never depend on it**: no code, build, test, config or deploy step may read from it. Deleting the folder must leave the project working exactly as before. (Scripts may write output there, as long as nothing reads it back.)
- If the project already uses a folder named `ai-exchange/` for something of its own (its code, build, tests or deployment read from it), leave those files alone: don't move, tidy, delete or ignore them, and tell the user.
- Screenshots of bugs reported on the plan page are kept in `ai-exchange/inbox/` and linked from the bug. Before deleting or moving files there (also when the user asks to clear the inbox), run `plans bugs` and tell the user which of them belong to open bugs; the bug then shows them as deleted.
- Keep it organised: use subfolders for groups of related files (e.g. `test-runs/` for many result files of one kind, `screenshots/`), but don't make a folder per single file. Use clear, dated names where helpful.

### Explaining the folder in the project's README

When the hook reports that it just created `ai-exchange/`, or when you notice the project's README doesn't mention the folder, add a short section to the README (`README.md` in the project root) at the next good moment, and tell the user in one line. Adapt the wording to the README's language and style:

```markdown
## ai-exchange folder

`ai-exchange/` is where the project owner and AI agents (Claude Code, Codex, Copilot) swap files: screenshots, exports, test results and notes. The folder is not part of the project: nothing in the code, build, tests or deployment reads it, and deleting it changes nothing.
```

If the project has no README, ask the user whether to create one. Don't add the section twice.

## Plans

Whenever we make a plan (a piece of work in several steps), keep it in the plans database, so the user can see all plans and where we are.

- **Where:** one database for all projects, in the user's home folder (kept by Agentcrowsnest, not in the project). Read and change it only with the **plans command**, run from the project:

  ```sh
  ~/.local/bin/agentcrowsnest plans            # where the work stands
  ~/.local/bin/agentcrowsnest plans --help     # every command
  ```

  (If `agentcrowsnest` is on the PATH, `agentcrowsnest plans` is the same. If `~/.local/bin/agentcrowsnest` is missing, the command is `bin/agentcrowsnest plans` next to this rules file.)
- **Page:** the **Plans** button on the Agentcrowsnest overview (http://localhost:47800) shows the project's plans, live.
- **Two levels:** plans and their steps. Plan status `future` / `current` / `done`; step status `todo` / `current` / `done`.
  - New plan with steps: `add-plan "Title" --summary "…" --step "First" --step "Second"`; steps not worked out yet: `--steps-later`; many fields at once: `add-plan --from plan.json` (format in `--help`).
  - A step starts / finishes: `start-step N` / `finish-step N --note "…"` (the plan in progress; another plan: `start-step PLAN N`).
  - Git: `finish-step N --commit 3614702` or `--pr 12`; `add-ref pr 12` for the whole plan (also `commit`, `branch`).
  - Links: `add-link "Design" URL`.
  - A plan is finished: `set-plan PLAN --status done`.
- **Ids and search:** every entry has a short id: a plan's id (`plans-db`), a step (`plans-db/3`), `bug-4`, `decision-3`, `note-5`. When the user asks you to find something in the plans, bugs, decisions or things to know, run `search "…"` and answer with the ids (and titles): the user can type an id into the search on the plan page to open that entry. Use the ids when you refer to entries, too.
- **History:** finished plans stay (the command doesn't remove them). Only one plan is in progress at a time; the command keeps the started and finished dates.
- **At the start of a session** you get a short note with the plan and step in progress, open decisions, things to know and open bugs, if there are any. Don't start on the plan unless the user asks; when they do, or ask where things stand, run the command first for the details.
- **When to update:** when a plan is made or changed, and whenever a step starts or finishes.

### Open decisions, things to know and bugs

Three lists per project, next to the plans (the plan page shows them on their own pages). Keep them short and real: one item per thing, a title that says it in a few words, details in `--detail`.

- **Open decision:** a choice that is put off: the user says "we'll decide later", or a question comes up that doesn't block the current step. Record it right away: `add-decision "Which payment provider?" --detail "…" --plan PLAN --step N` (plan and step if it belongs to one). When it is settled, by the user or together: `decide N "Stripe, because …"`. Before starting a step, look at `decisions` for ones that belong to it.
- **Thing to know:** anything the user should know or do themselves that is easy to miss: a manual step, a setting to change, a limit, a cost, a risk, an expiry date, a workaround that should go later. `add-note "Renew the API key before 1 March" --detail "…" --plan PLAN --step N`. Record it **right away, as soon as the piece of work (or step) that brings it is done**, before you report back: the user can end the session at any time, and what was only said in the chat is lost then. Also when you say it in your reply. Not for what the work did (that goes in the step's note).
- **Bug:** something in the project that doesn't work as it should, found by the user or by you, that isn't fixed in the same piece of work (fix small ones right away instead). `add-bug "Week view shows Sunday twice" --detail "how to see it, what should happen" --plan PLAN --step N`. When it is fixed: `fix-bug N "what fixed it, PR #14"`; back again: `reopen-bug N`. Delete one only when the user asks (`delete-bug N`); if it had a GitHub issue, tell the user with the issue's link (the issue stays on GitHub). List: `bugs` (`--all` with the fixed ones). Not for planned features (those are plans or steps).
  - **Bugs the user reports** on the plan page are usually organized within seconds by a short background run. The ones still shown as `[new, from the user]` (the session note, your next prompt and the plans command say when there are some) are written quickly, with typos. Organize each one when you next update the plans: fix the typos and write a clear title and detail with the same meaning, in the user's language (`tidy-bug N --title "…" --detail "…"`, also `--plan PLAN --step N` if it belongs to one; the user's own words stay). Look at its screenshots (paths in `ai-exchange/inbox/`). Then add an open question for each thing that is missing to understand or reproduce it, such as the version, device or browser, the steps, or what was expected: `ask-bug N "Which browser and version?"`. Don't guess the answers. The user may answer on the plan page, or not.
  - **Before you start working on a bug**, read it again (`bugs`) and ask the user the open questions that still have no answer. Record answers they give in the chat with `answer-bug N Q "…"`. If they don't know, go ahead with what you have.
- Tell the user in one line when you record one ("Noted as an open decision: …", "Noted as bug #3: …"), and when you organize bugs the user reported ("Organized bug #4 and added 2 questions on the Bugs tab").
- Mention the Plans button to the user when a plan is created or finishes, in one line.

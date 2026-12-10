# Agentcrowsnest

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/banner-dark.png">
  <img src="docs/banner-light.png" alt="Agentcrowsnest: keep watch over your agents. Free and open source, works with your AI coding agents. Next to it, three project cards: web-app needs you (red), api-server working (green), docs-site waiting (yellow)." width="100%">
</picture>

**Keep watch over your agents.** A crow's nest is the lookout at the top of a ship's mast; Agentcrowsnest is the lookout over your AI coding agents.

A workspace for you and your agents: [Claude Code](https://claude.com/claude-code), [Codex CLI](https://github.com/openai/codex) and [GitHub Copilot CLI](https://github.com/features/copilot/cli). It gives you a shared folder in every project where you and your agents swap files, your plans kept in one place so every agent session knows where the work stands, and one browser page with all your projects that shows which agent is working and which one needs you. Install it in a minute; your own settings stay as they are.

> [!NOTE]
> **Best in a terminal, for now.** Agentcrowsnest is made for agents you run in a terminal (also the terminal inside VS Code or Cursor). The Claude desktop app works too, with limits: **Terminal** brings the app forward, but not always the right chat, and **Start** opens a terminal. The Codex app isn't tested yet.

**Contents**

- [How to start](#how-to-start)
- [What you get](#what-you-get)
  - [An ai-exchange folder in every project](#an-ai-exchange-folder-in-every-project)
  - [Plans](#plans): [the plan page](#the-plan-page), [Discuss](#discuss), [open decisions, things to know and bugs](#open-decisions-things-to-know-and-bugs)
  - [The overview](#the-overview)
  - [Remote dashboard](#remote-dashboard)
- [Install](#install) · [Supported terminals](#supported-terminals) · [Update](#update) · [New computer](#new-computer) · [Remove](#remove)
- [Agents on a server over SSH](#agents-on-a-server-over-ssh)
- [Troubleshooting](#troubleshooting) · [Manual setup](#manual-setup-without-the-installer) · [License](#license)

## How to start

You need macOS or Linux and Claude Code, Codex CLI or GitHub Copilot CLI, best run in a terminal (the Claude desktop app works [with limits](#supported-terminals)).

1. **Install** with one line in a terminal (more ways: [Install](#install)):
   ```bash
   curl -fsSL https://raw.githubusercontent.com/mertsenyurt/agentcrowsnest/main/get.sh | sh
   ```
2. **Restart agents that are already running**, so they load the hooks and the rules. Sessions you start from now on load them by themselves.
   - **Claude Code:** quit running sessions and start them again (or type `/hooks` once in each).
   - **Codex CLI:** restart running sessions. In any case, start `codex` and type `/hooks` once to review and trust the new hooks: Codex skips new hooks until you do.
   - **GitHub Copilot CLI:** restart running sessions; nothing else to do.
3. **Start an agent in a project, in a terminal.** Agentcrowsnest works through the agents you run in a terminal, so open one and start Claude Code, Codex or Copilot in your project's folder:
   ```bash
   cd ~/code/my-app
   claude        # or: codex, copilot
   ```
   The project gets an `ai-exchange/` folder, and the agent mentions that it added a note about it to the project's README.
4. **Open the overview:** http://localhost:47800 in your browser (bookmark it). Your project is there now, with a card that shows what the agent is doing: **green** working, **red** needs you, **yellow** waiting for your next message. Later you can also start an agent with **Start** on a project's card. The page's small helper starts by itself with your agent sessions and stops when no agent has run for a while; to start it right away and open the page, run `~/.local/bin/agentcrowsnest open` (or plain `agentcrowsnest open` with `~/.local/bin` on your `PATH`).
5. **Make a plan.** Ask the agent for work in several steps, for example:
   > Make a plan for adding a dark mode to the app.

   The agent saves the plan with its steps, and the project's card on the overview shows it, with a **Plans** button for the whole plan page. In any later session, ask "where are we?" or "go on with the next step".

### Things to try first

- **Discuss a step:** on the plan page, click **Discuss** next to a step and pick the agent: its terminal comes to the front, and your next message there is about that step.
- **Report a bug:** on the plan page's **Bugs** tab, type what went wrong (typos are fine) and paste a screenshot. An agent tidies it up within seconds and asks what's missing.
- **Hand over a file:** drag a screenshot from Finder onto the project's card, then tell the agent "look at the screenshot I just dropped".
- **Jump to the agent:** when a card turns red, click **Terminal** to bring that agent's terminal tab to the front.
- **On the iPad or another computer:** **Settings** (the gear) → **Remote dashboard** shows the overview there, view only, behind a PIN.

**From the terminal:** `~/.local/bin/agentcrowsnest` with `open` (the overview), `plans` (the project's plans, as the agents see them), `update` (install the newest version), `version` and `help`.

**Check it works:** in Claude Code, type `/hooks` to see the hooks. If the overview stays empty, see [Troubleshooting](#troubleshooting).

## What you get

Four things, all set up by the installer:

1. [An `ai-exchange/` folder in every project](#an-ai-exchange-folder-in-every-project), to swap files with your agents.
2. [Plans](#plans), kept in one database, with open decisions, things to know and bugs next to them.
3. [The overview](#the-overview): all your projects on one page, showing which agent works and which one needs you.
4. [The remote dashboard](#remote-dashboard): the overview on an iPad or a second computer.

### An ai-exchange folder in every project

- Created automatically when an agent starts in a project (not in your home folder).
- The place to swap files with your agents: drop screenshots or files in for them (or drop them onto the project on the overview: they land in `ai-exchange/inbox/`), and they put reports, exports and test results there for you.
- Never part of the project: nothing in your code, build, tests or deployment may read it, so deleting it changes nothing.
- Keep it out of git if your repository is public or shared: it can hold screenshots and files you don't want to publish. Add this line to your project's `.gitignore` (files already committed stay tracked until you run `git rm -r --cached ai-exchange`):
  ```
  ai-exchange/
  ```
  In a private repository of your own you can also commit it, so the files are there on your other computers. Agents follow what your `.gitignore` says.
- Kept tidy: related files go into subfolders.
- The first time it appears in a project, the agent adds a short note about it to the project's README.

### Plans

Kept in one database, shown on the overview.

- Whenever you and an agent (Claude Code, Codex or Copilot) make a plan (work in several steps), the agent keeps it in a small database in your home folder, one for all projects. Nothing about plans is written into your projects.
- The agent uses the plans command for it (`~/.local/bin/agentcrowsnest plans`, see `--help`): add a plan, start and finish steps, note the pull request or commit of a step. The command keeps the rules: one plan in progress at a time, start and finish dates, finished plans stay.
- **Every new session knows where you are:** when an agent starts in a project, it gets a short note with the plan and step in progress, and you see the same in one line in the terminal (in Codex, with your first message). Just ask "where are we?" or "go on with the next step".
- The database is `~/.local/state/agentcrowsnest/plans.db`. It stays on your computer and isn't backed up anywhere: it doesn't move to a new computer with your projects.

#### The plan page

- The **Plans** button on the overview shows the project's plans in two levels: all plans (now, coming up, finished) and the steps of each, with progress, "We are here", notes and pull request or commit links. It opens on the current plan and follows along live while the agent works.
  - **Change the order** of the plans coming up: drag a plan by its handle (⋮⋮) with the mouse or a finger, or focus the handle and press the up and down arrow keys. The new order is saved in the plans database right away, so the agents see it too. The plan in progress stays on top; finished plans stay sorted by date.
- Finished plans stay, newest first: the 10 most recent, then **Load more**.
- **Search:** the search box next to the tabs on the plan page (or press `/`) finds plans, steps, bugs, open decisions and things to know, by text or by id. Every entry has a short id (`plans-db`, `plans-db/3` for a step, `bug-4`, `decision-3`, `note-5`); click it to copy it. Ask an agent to find something and it answers with ids: type one into the search and the page opens that entry and lights it up. The **i** next to the search explains this. Ids are never given out twice: a renamed plan is still found by its old id, and the number of a deleted bug (or, later, decision or thing to know) isn't used again. Step ids (`plans-db/3`) follow the step's place in the plan, so they can shift when steps are added or removed.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/plan-page-dark.png">
  <img src="docs/plan-page-light.png" alt="The plan page for an example recipe app: on top the tabs Plans, Bugs (3, with a red dot), Open decisions (2) and Things to know (2), and the search box; all plans on the left (now, coming up, finished), the current plan on the right with a progress bar, its steps with notes and pull request or commit chips, and a 'We are here' marker." width="900">
</picture>

*Example: the plan page of a made-up recipe app. Click a plan on the left to see its steps.*

#### Discuss

- Every plan and step on the plan page has a **Discuss** button. It shows a small panel with the Terminal button of each agent running in the project (or **Start Claude** / **Start Codex**). Click one: the terminal comes to the front, and your next message there comes with "this is about step 3 of the meal planner", so you don't have to explain which step you mean. It works in Claude Code and Codex.
  - The plan window on the overview (click a card's plan) has the same **Discuss** buttons, on the plan and on each step.
  - The note waits for your next message for up to 10 minutes. A bar on the plan page shows it, with **Cancel**.
  - Tick **Don't show this again** and Discuss goes straight to the agent when only one runs in the project. Settings on the overview brings the panel back.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/discuss-dark.png">
  <img src="docs/discuss-light.png" alt="The plan page with the Discuss panel open under step 4 'Share the week with family': it says the next message to the agent will be about that step, with a Terminal button for Codex (waiting) and one for Claude (working), and a 'Don't show this again' checkbox." width="900">
</picture>

*Discuss on a step: pick the agent, and your next message there is about that step.*

#### Open decisions, things to know and bugs

Next to the plans, each project has three short lists the agent keeps for you.

- An **open decision** is a choice put off for later ("we'll decide that later", or a question that doesn't block the step). When it's settled, the agent marks it decided, with the answer.
- A **thing to know** is what you should know or do yourself after a piece of work and could easily miss: a manual step, a setting, a limit, a cost, a risk, a date.
- A **bug** is something that doesn't work as it should, found by you or the agent and not fixed in the same piece of work. Tell the agent about one and it notes it; when it's fixed, the agent marks it fixed with what fixed it ("PR #14"). Fixed bugs stay underneath. The list comes a page at a time (20 open, 10 fixed); **Show more** loads the next ones, and the count on the tab is always the total. Open decisions (and the decided ones) and things to know page the same way, newest first. **Delete** next to a bug removes it (after asking); if the bug was synced with GitHub, its issue stays there, and the page tells you so with a link, so you can close it on GitHub yourself.
- **Report a bug yourself** on the **Bugs** tab: type what went wrong (typos are fine) and add screenshots by choosing, dropping or pasting them; they're saved in the project's `ai-exchange/inbox/` (if you delete one there later, the bug shows it as deleted, and agents warn you before they clear the inbox). Right away, a short Claude Code run in the background (the small Haiku model, about 10 seconds; it may only read that bug's screenshots) organizes the bug: it fixes the typos, writes a clear title and description (your own words stay under **Your words**), and adds open questions for what's missing, such as the version or the steps. You can answer them on the bug, or leave them. A **red dot** on the Bugs tab shows that an agent organized a bug since you last looked. Before an agent starts working on a bug, it asks you the questions that are still open. Without Claude Code, or if that run fails, the next agent session organizes it, and an agent that is already running hears about it with your next message. To turn the quick run off, set `AGENTCROWSNEST_TIDY_BUGS=off`.
- **Sync with GitHub / GitLab** (top right of the Bugs tab, when the project's git remote `origin` is on github.com or a GitLab: gitlab.com, or a self-hosted GitLab whose host has "gitlab" in its name or is set in `GITLAB_HOST`): open bugs without an issue become GitHub issues (label `bug`, with their screenshots uploaded; screenshots added later go on as a comment), open issues labelled `bug` become bugs, and closing or reopening on one side does the same on the other. **Nothing is ever deleted**, on either side: an issue that's deleted on GitHub leaves its bug as it is. **Several people can sync the same repository:** each has their own plans and bug numbers on their own computer, a teammate's issue labelled `bug` becomes a bug in your list too, and fixing it on one side reaches the other with the next sync (texts aren't synced again later). It uses [GitHub CLI](https://cli.github.com) (`gh`) or [GitLab CLI](https://gitlab.com/gitlab-org/cli) (`glab`), signed in with `gh auth login` / `glab auth login`. Bitbucket can't sync: Atlassian shut down Bitbucket's issue tracker in August 2026. A project on neither shows **Connect to GitHub or GitLab** instead: it asks whether you want to, and an agent sets it up with you (it asks before it creates a repository or pushes anything).
- The plan page has a row on top: **Plans**, **Bugs**, **Open decisions** and **Things to know**, with counts. The lists have their own background colour (rose, amber, teal); each item shows which plan or step it belongs to, and has a **Discuss** button, so you can settle a decision with the agent right away. Decided ones stay underneath with their answer.
- A new session's note counts them too ("2 open decisions and 1 open bug").

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/decisions-dark.png">
  <img src="docs/decisions-light.png" alt="The plan page's Open decisions page for the made-up recipe app, on a light amber background: the row on top shows Plans, Bugs (3), Open decisions (2) and Things to know (2). Two open decisions, each with a Discuss button, its details and the plan or step it belongs to: 'Share by link or by family accounts?' (step 4 of Weekly meal planner) and 'Free or paid nutrition database?' (plan Nutrition facts). Under Decided: 'Does the week start on Monday or Sunday?', decided: Monday; a setting for Sunday can come later." width="900">
</picture>

*Open decisions: choices put off for later, each with Discuss. Things to know looks the same, in teal.*

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/bugs-dark.png">
  <img src="docs/bugs-light.png" alt="The plan page's Bugs page for the made-up recipe app, on a light rose background, with Sync with GitHub at the top right and a Report a bug box (text field, Add screenshots, Add bug). Under it the open bugs, each with its id and a Discuss button: 'Cooking timer stops when the phone is locked' (reported by the user and just organized: a red dot, Your words, a screenshot of a paused timer, and Questions for you, one answered: iPhone 15, iOS 26.1, one still open with an answer field), 'Week view jumps back to today after a drag' (step 2 of Weekly meal planner) and 'Shopping list counts eggs twice' (step 3). Under Fixed: 'Search ignores accents', fixed: Search compares letters without accents, PR #9." width="900">
</picture>

*Bugs: report one yourself with screenshots; an agent organizes it and asks what's missing.*

### The overview

All your projects on one page, at http://localhost:47800. For when you work on several projects at once, each with its own agent in its own terminal.

- One card per project, coloured by what its agent is doing: **red** = needs you (a permission prompt or a question is waiting), **green** = working, **yellow** = waiting for your next prompt. Each agent session in the project gets its own line. Each agent has its own colour: **Claude** orange, **Codex** black (white in dark mode), on the agent badge, the agent names and the Start buttons.
- Cards stay in a fixed order (by name), so they don't jump around when a status changes.
- Each card shows the current plan and the step the work is on. Click it to see the whole plan with all its steps, with **Discuss** on the plan and each step; **Plans** opens the project's plan page.
- **Drop files onto a project** (drag them from Finder onto its card or row): they're saved in that project's `ai-exchange/inbox/`, and the card lists what was added. Existing files are never overwritten (a second `photo.png` becomes `photo (2).png`); folders aren't supported, up to 500 MB per file. Then tell the agent, e.g. "look at the screenshot I just dropped"; the rules tell it to look in the inbox.
- **Terminal** brings that agent's terminal tab to the front: the exact tab in iTerm2 and Terminal.app, the pane in tmux, the project's window in VS Code or Cursor (there the button says **Editor**). Other terminals: the app comes forward ([Supported terminals](#supported-terminals)).
- **Folder** opens the project's `ai-exchange/` folder in Finder (on Linux, your file manager), to drop files in or pick up what the agent left there.
- **Start Claude** / **Start Codex** / **Start Copilot** (in the agent's colour, next to **Plans**) appears on projects where no agent is running. It opens a new terminal in that project and starts the agent that last worked there. If both agents have worked there, an outlined button next to it starts the other one. The terminal is a new tab in iTerm2 or a new window in Terminal.app, whichever the project's agent last ran in (otherwise iTerm2 if it's installed, else Terminal.app). The card shows the new session a few seconds later. Needs macOS.
- The browser tab counts the agents that need you ("(1) Agents").
- **Notifications:** the bell (top right) has three levels. Each click moves to the next and shows for two seconds what it means:
  - grey, crossed out: no notifications
  - **red**: only when an agent needs you, i.e. waits for your approval or ends its reply with a question ("blog asks you")
  - **blue**: also whenever an agent finishes its turn ("blog: agent finished")

  The notification shows the end of the agent's reply; click it to bring that agent's terminal to the front. Notifications come while the overview is open in a browser tab (it can be in the background).
- **Settings:** the gear next to the bell shows which Agentcrowsnest version you have (version number and commit), the result of the last update check, **Check for updates** (checks GitHub right away) and **Update** when a newer version is there. A blue dot on the gear means an update is waiting.
- **Appearance:** Settings → **Appearance** picks **Automatic** (follows your system's light or dark mode), **Light** or **Dark**. The choice is saved in this browser and applies to the overview, the plan pages and the remote dashboard's PIN page.
- **Tips:** each time the overview opens it shows one random tip about a feature (never the same one twice in a row). **Next tip** shows another one right away (each once before any repeats), **Don't show this tip again** hides that tip, **Don't show tips** turns them off, × just closes it. These choices are saved in this browser; **Show tips again** in Settings brings the tips back.
- Works with Claude Code, Codex CLI and GitHub Copilot CLI side by side. Copilot's colour is purple.
- Card view, and a compact view with one line per project (automatic from 7 projects on).
- **Remote dashboard:** see the overview on an iPad or another computer on your network (see [Remote dashboard](#remote-dashboard)).
- Nothing to start or keep running: a small local helper starts with your first agent session and stops itself after 15 idle minutes. It only listens on your own computer (unless you switch on the remote dashboard).

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/agent-overview-dark.png">
  <img src="docs/agent-overview-light.png" alt="The overview, with the Agentcrowsnest logo and name at the top, and four made-up projects in a fixed order: blog (green: one session working, one waiting), notes-app (no agent running, with an orange Start Claude button and an outlined Codex button), recipe-app (red: needs you, with a red Terminal button) and shop (green: Codex CLI working). Agent badges are orange for Claude Code and black for Codex. Each card shows the current plan, the current step and a progress bar." width="900">
</picture>

*Example with made-up projects. Bookmark http://localhost:47800.*

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/settings-dark.png">
  <img src="docs/settings-light.png" alt="The Settings dialog: Agentcrowsnest version 1.7.0, commit b1c2d3e, a blue box saying version 1.8.0 is available (2 changes) with the list of what's new and when it was checked, the buttons Check for updates and Update, then Appearance with Automatic, Light and Dark." width="560">
</picture>

*Settings, with an update waiting.*

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/tip-dark.png">
  <img src="docs/tip-light.png" alt="A tip box under the overview's header: a lightbulb, 'Tip: Drag files from Finder onto a project to save them in its ai-exchange/inbox/. Then tell the agent, e.g. look at the screenshot I just dropped.', and under it the choices Next tip, Don't show this tip again and Don't show tips, with a close button in the corner." width="900">
</picture>

*A tip when the overview opens.*

### Remote dashboard

The overview on an iPad or a second computer. For keeping an eye on your agents from across the room: an iPad on the desk, a second screen, a laptop on the sofa.

- **Off until you switch it on:** Settings (the gear) → **Remote dashboard**. Settings then shows the address to open on the other device (with a QR code to scan) and a 4-digit **PIN**.
- **View only:** the other device sees the project names, what each agent is doing and the plans. It has no buttons that act on your computer (no Terminal, Start, Folder or file drop), and it never sees folder paths, the agents' messages or your files.
- **Sign in once:** each device enters the PIN once and stays signed in. **New PIN** signs out every device. Wrong PINs are slowed down, and after 10 wrong PINs the login locks until you make a new PIN.
- **Alerts on the page:** when an agent needs you or asks you a question, a red banner names the project and its card pulses. The speaker button turns on a short chime (browsers play sound only after a tap, so after a reload tap once to turn it back on).
- **Several computers:** each computer has its own dashboard, address and PIN, and shows its name ("Agents on Studio Mac"). Signing in to one doesn't sign you in to another.
- Works on old devices too, back to iPads with iOS 10.
- **Light or dark per device:** the gear on the dashboard opens Settings with just **Appearance**, so each device can pick Light, Dark or Automatic for itself. (Old iPads can't tell the system's setting, so there Automatic is light; pick Dark by hand.)
- The dashboard works while your computer is awake and the helper runs. macOS may ask once whether Python may accept incoming connections: allow it.
- **Only on networks you trust:** the connection is plain http, not encrypted. Someone else on the same Wi-Fi could read the PIN and the dashboard. Fine at home or in your office; don't switch it on in a café, hotel or other public Wi-Fi.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/remote-dashboard-dark.png">
  <img src="docs/remote-dashboard-light.png" alt="The remote dashboard, headed Agentcrowsnest on Studio Mac, with four made-up projects: a red banner says recipe-app needs you; blog (green, working and waiting), notes-app (no agent running), recipe-app (red, needs you) and shop (green, Codex working), each with its current plan and progress. No buttons except Cards, Compact and a speaker button for the alert sound." width="900">
</picture>

*The remote dashboard, view only, with an alert.*

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/remote-settings-dark.png">
  <img src="docs/remote-settings-light.png" alt="The Remote dashboard section in Settings: the switch is on, a QR code, the address http://192.168.1.20:47801 (or http://Studio-Mac.local:47801), PIN 4821, signed in: iPad, and a New PIN button." width="560">
</picture>

*Switching it on in Settings: scan the QR code on the other device and enter the PIN.*

## Agents on a server over SSH

Run agents on a home server or remote Linux machine and use the full overview — Terminal, Discuss, Start, plans, file drops — from your laptop's browser, over SSH.

**Connect from your laptop:**

```bash
agentcrowsnest connect yourserver        # or user@yourserver
```

This picks a free local port (47810 or higher, so it doesn't clash with a local Agentcrowsnest on 47800), opens the tunnel, opens the browser and waits. Press **Ctrl-C** to close the tunnel.

Or forward the port yourself and open it manually:

```bash
ssh -N -L 47810:127.0.0.1:47800 yourserver
# then open http://localhost:47810/
```

**What works over SSH:**

- **Terminal** selects the agent's tmux pane on the server; switch to the window yourself.
- **Discuss** types what the next message is about into the tmux prompt.
- **Start** starts a new agent in a new tmux window on the server.
- **Plans**, bugs, decisions and file drops work the same as local.

**On the server:** when an agent session starts over SSH, the session-start note shows the tunnel command. `agentcrowsnest open` on the server also prints it.

## Install

You need macOS or Linux and at least one of Claude Code, Codex CLI or GitHub Copilot CLI, best run in a terminal (the Claude desktop app works [with limits](#supported-terminals); the Codex app isn't tested yet). The installer sets up each agent it finds; none of them is required on its own.

**Install** (one line in a terminal; nothing else needed, Agentcrowsnest brings its own Python):

```bash
curl -fsSL https://raw.githubusercontent.com/mertsenyurt/agentcrowsnest/main/get.sh | sh
```

Then restart any agents that were already running. That's it. The script downloads the newest release for your computer (macOS Apple Silicon or Intel, Linux x86_64 or arm64) from GitHub Releases, checks it against the release's checksums, and unpacks it into `~/.local/share/agentcrowsnest/<version>`. Run the same line again to reinstall; `AGENTCROWSNEST_VERSION=1.0.0` in front of `sh` installs that version instead.

**Or from a git clone** (to work on Agentcrowsnest, or to follow every change before it is released). This needs git and `python3` (on a Mac, it comes with the Xcode command line tools: `xcode-select --install`):

```bash
git clone https://github.com/mertsenyurt/agentcrowsnest.git
cd agentcrowsnest
./install.sh
```

Keep the cloned folder where it is (any place works); the installer links to it. If you move it later, run `./install.sh` again from the new place. Installing the release later switches over to it (the clone stays as it is), and `./install.sh` in a clone switches back.

Running it again is safe: nothing gets added twice. If you install Claude Code, Codex CLI or GitHub Copilot CLI later, run `~/.local/bin/agentcrowsnest install` (or `./install.sh` in a clone).

Then go on with [How to start](#how-to-start), from step 2.

### Supported terminals

The agent's status, the plans and the `ai-exchange/` folder don't depend on which terminal you use. What differs is how close the buttons on the overview and the plan page get you to the agent:

| Terminal | **Terminal** button | **Start** opens the agent in | **Discuss** types what it is about into the prompt |
|---|---|---|---|
| iTerm2 (macOS) | the exact tab or split pane | a new iTerm2 tab | yes |
| Terminal.app (macOS) | the exact tab | a new Terminal.app window | no |
| tmux inside iTerm2 or Terminal.app (macOS) | the tmux pane and its terminal tab | iTerm2 or Terminal.app | yes |
| tmux inside another terminal (macOS) | selects the pane; you switch to the window yourself | iTerm2 or Terminal.app | no |
| Terminal inside VS Code, Cursor and other VS Code forks (macOS) | the project's editor window (the button says **Editor**) | iTerm2 or Terminal.app | no |
| Ghostty, Warp, WezTerm and other terminal apps (macOS) | brings the app forward; you pick the tab yourself | iTerm2 or Terminal.app | no |
| Claude desktop app, Code tab (macOS) | brings the app forward, not always the right chat | iTerm2 or Terminal.app, not the app | no |
| tmux (Linux) | selects the pane; you switch to the window yourself | not available: tells you the command to run | yes |
| Other terminals (Linux) | no button | not available: tells you the command to run | no |

Where Discuss doesn't type into the prompt, it works as described under [Discuss](#discuss). Start uses iTerm2 or Terminal.app, whichever the project's agent last ran in; otherwise iTerm2 if it's in Applications, else Terminal.app.

## Update

Agentcrowsnest checks for updates by itself. When an agent session starts (at most every 6 hours), it looks in the background whether GitHub has newer changes. If it does:

- the overview shows a banner with the new version number, **What's new**, **Later** and **Update**, and a blue dot on the Settings gear,
- Claude or Codex mentions it once, in one line.

To check right away, open **Settings** (the gear on the overview) and click **Check for updates**. Settings also shows the version you have.

Nothing changes until you click **Update** (in the banner or in Settings). It updates your clone with `git pull --ff-only` (never over your own changes) and runs `install.sh` when the update changed it. An install from the binary release (`get.sh`) instead checks GitHub's latest release, and **Update** (or `agentcrowsnest update`) downloads and checks the new version, tries it, then switches to it; the version before stays in `~/.local/share/agentcrowsnest/` until the next update, and the overview helper restarts into the new one. The new version applies from your next agent session; a running overview helper restarts itself with the new code.

To update by hand (`~/.local/bin/agentcrowsnest update` does the same as the button), or in a clone:

```bash
cd agentcrowsnest
git pull
```

The check leaves a clone alone that is on another branch or has local changes or commits (for example while you work on Agentcrowsnest itself). To turn it off, set `AGENTCROWSNEST_UPDATE_CHECK=off` (in your shell profile, or under `"env"` in `~/.claude/settings.json`).

## New computer

Same as installing (the `curl` line, or clone and `./install.sh`), then start your agents (restart any that were already running). Your plans stay on the old computer: they are in its `~/.local/state/agentcrowsnest/plans.db`. Copy that file to the same place on the new computer (with no agent running) to take them along.

## Remove

```bash
cd agentcrowsnest
./uninstall.sh
```

Installed from the binary release (`get.sh`): run `~/.local/bin/agentcrowsnest uninstall`. It also deletes the version folders in `~/.local/share/agentcrowsnest/` (only those; anything else you put there stays).

This removes the links (`~/.local/bin/agentcrowsnest`, `~/.local/share/agentcrowsnest/current`, and `~/.claude/agentcrowsnest` from earlier versions), the import line and the hooks (also Codex's hooks and its `AGENTS.md` block, and Copilot's hooks file and instructions block), stops the overview helper and deletes its status files. Your plans stay in `~/.local/state/agentcrowsnest/plans.db` (used again if you install again; delete it if you don't need them). The `ai-exchange/` folders in your projects stay; delete them if you like.

## Troubleshooting

**"SessionStart hook error … Agentcrowsnest: … not found"** when Claude Code starts: `~/.local/bin/agentcrowsnest` is missing, or `~/.local/share/agentcrowsnest/current` points to a folder that no longer exists (for example after moving or deleting the cloned repo). Run `./install.sh` again in the folder you cloned and restart your agents. Until then, the agents also don't get the rules, because they're read through the same link.

**The overview says "The helper isn't running".** It starts with your next Claude Code, Codex or Copilot session. To start it right away (and open the overview): `~/.local/bin/agentcrowsnest open`

**A project or session is missing on the overview.** A project shows up once an agent has run in it with the hooks installed. Sessions that were already running before you installed only appear after their next event (send a prompt). Codex sessions appear as soon as `codex` runs in a terminal; if they never change status, type `/hooks` in Codex and trust the hooks.

**A project has no Plans button.** It appears once the project has a plan in the database. Before version 1.3.0, plans were kept in each project's `ai-exchange/plans/plans.js`: ask the agent there to "move the plans from plans.js into the plans database with the plans command (add-plan --from), check them, then delete plans.js and the old ai-exchange/index.html".

**No notifications.** Click the bell: switching it on shows a sample notification. If none appears, allow notifications for your browser in System Settings → Notifications, and for http://localhost:47800 in the browser's site settings (a faded bell means the browser blocks them). Keep the overview open in a tab; Chrome may delay notifications by up to a minute in a tab that has been hidden for long.

**The Terminal or Start button says "macOS blocked it".** macOS asks once whether the helper may control your terminal app. If you declined, allow it under System Settings → Privacy & Security → Automation.

**The remote dashboard doesn't open on the other device.**
- Both devices must be on the same network.
- Try the other address shown in Settings.
- If macOS asked whether Python may accept incoming connections and you declined, allow it under System Settings → Network → Firewall → Options.
- The computer must be awake.

If the page says "This browser couldn't run the page", please open a [GitHub issue](https://github.com/mertsenyurt/agentcrowsnest/issues) with that message.

**Using the full overview from another computer** (for example a virtual machine's host, or a home server over SSH): see [Agents on a server over SSH](#agents-on-a-server-over-ssh).

## Manual setup (without the installer)

1. Link this clone and the command:
   ```bash
   mkdir -p ~/.local/share/agentcrowsnest ~/.local/bin
   ln -sfn "$PWD" ~/.local/share/agentcrowsnest/current
   ln -sfn ~/.local/share/agentcrowsnest/current/app/bin/agentcrowsnest ~/.local/bin/agentcrowsnest
   chmod +x app/bin/agentcrowsnest app/agentcrowsnest.py app/hooks/ai-exchange.sh app/hooks/agent-status.py
   ```
2. Claude Code: add this line to `~/.claude/CLAUDE.md` (create the file if needed):
   ```
   @~/.local/share/agentcrowsnest/current/app/rules.md
   ```
3. Claude Code: add the hook to `~/.claude/settings.json`, next to your other settings:
   ```json
   {
     "hooks": {
       "SessionStart": [
         { "hooks": [{ "type": "command", "command": "f=\"$HOME/.local/bin/agentcrowsnest\"; if [ -x \"$f\" ]; then \"$f\" folder-hook; else echo \"Agentcrowsnest: $f not found. Install Agentcrowsnest again (see its README).\" >&2; exit 1; fi" }] }
       ]
     }
   }
   ```
4. For the overview, add this hook to each of these events in the same `hooks` object: `SessionStart`, `UserPromptSubmit`, `PermissionRequest`, `Notification`, `PostToolUse`, `PostToolUseFailure`, `Stop`, `StopFailure`, `SessionEnd`:
   ```json
   { "hooks": [{ "type": "command", "command": "f=\"$HOME/.local/bin/agentcrowsnest\"; [ -x \"$f\" ] && \"$f\" hook claude; exit 0", "timeout": 10 }] }
   ```
   For Codex CLI, add the same to `~/.codex/hooks.json` with `codex` instead of `claude` at the end, on `SessionStart`, `UserPromptSubmit`, `PermissionRequest`, `PostToolUse`, `Stop`, `Interrupt` and `SessionEnd`, and tell Codex in `~/.codex/AGENTS.md` to read `~/.local/share/agentcrowsnest/current/app/rules.md` at the start of every session.

Or open Claude Code in this folder and ask it to "set up these settings as described in the README".

## ai-exchange folder

This repo uses its own setup too: `ai-exchange/` is where the project owner and AI agents (Claude Code, Codex) swap files: screenshots, exports, test results and notes. The plans are on the overview (its **Plans** button). The folder is not part of the project: nothing in the code, build, tests or deployment reads it, and deleting it changes nothing.

## Wishes and bug reports

I don't have the capacity to review pull requests, so I don't accept them. Your wishes and bug reports are welcome: open a [GitHub issue](https://github.com/mertsenyurt/agentcrowsnest/issues) or write to [contact@agentcrowsnest.com](mailto:contact@agentcrowsnest.com).

## License

Agentcrowsnest is made by Mert Şenyurt and licensed under the [Apache License 2.0](LICENSE): you may use, change and share it, also commercially, as long as you keep the `LICENSE` and `NOTICE` files. The license doesn't cover the name Agentcrowsnest or its logo, so a fork needs its own name.

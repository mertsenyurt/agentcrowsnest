# Working on Agentcrowsnest

Rules for changing this repository (Agentcrowsnest, called claude-settings before version 1.6.0 of the old repository). (`app/rules.md` is something else: the rules Agentcrowsnest installs for every project and every agent.)

## Names

- The product is **Agentcrowsnest** (one word; the wordmark sets "crowsnest" in bold). Its page is "the overview".
- New settings from the environment are `AGENTCROWSNEST_*`, read through `app/hooks/names.py` (which also reads the old `AGENT_OVERVIEW_*` / `CLAUDE_SETTINGS_*` names). The state folder comes from `names.state_dir()`.
- Dark mode is `:root[data-theme="dark"]`, never `@media (prefers-color-scheme: dark)`: a small script at the top of each page (overview, plan page, PIN page in `server.py`) sets `data-theme` from Settings → Appearance (browser key `agentcrowsnest-theme`; Automatic follows the system).
- The logo is `app/overview/brand/` (icons) and the inline SVG in the page headers, in `--brand` (#1f3a6e light, #a9c0f5 dark). The brand colour is for the logo only, never a status or agent colour.

## Version number

- `VERSION` holds the version (`1.2.3`: major.minor.patch, digits only). The overview shows it, and the update banner shows the version waiting on GitHub.
- **Every pull request raises it, once**, in the same PR:
  - patch (`1.0.0` → `1.0.1`) for fixes and small changes (wording, docs, the plan page data),
  - minor (`1.0.0` → `1.1.0`) for new features,
  - major only when the user asks for it (e.g. a change that needs people to do something by hand).
- If the PR already raised it, don't raise it again for more commits on the same PR. If a PR was merged and work continues on a new branch, that new PR raises it again.

## Tips on the overview

- The agent overview shows one random tip when it opens. The tips are the `TIPS` list in `app/overview/index.html`.
- **Every new overview feature adds a tip** in the same PR (one or two short sentences, `**bold**` for button names). Change a tip when its feature changes; remove it when the feature goes.
- Each tip has a short, fixed `id`: browsers remember hidden tips by it. Never change or reuse an id; a new tip gets a new one.

## Old browsers (the overview page)

The remote dashboard serves `app/overview/index.html` to other devices, including old iPads (iOS 10, Safari 10). One thing Safari 10 can't read stops the whole page, so:

- **JavaScript at ES2017.** No `?.`, `??`, `{...obj}` (use `Object.assign`), `catch {}` without a variable, `flat`/`flatMap`, `replaceAll`, `Object.fromEntries`, `AbortController`, `ResizeObserver`. Check the script with a parser set to ES2017 (e.g. acorn with `ecmaVersion: 2017`).
- **Keep the script wrapped in its function.** Safari 10 refuses a top-level `let`/`const` with the same name as an element id.
- **Send `credentials: 'same-origin'` with every `fetch`.** Old Safari sends no cookies without it.
- **CSS:** new layout features need a fallback. Flex `gap` gets margins under `.no-flex-gap`; grids also get `grid-gap`; `subgrid` and `color-mix` get `@supports not (…)` blocks; `<dialog>` has a fallback (`.no-dialog`). New browsers must look the same as before.

#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 Mert Şenyurt
# SPDX-License-Identifier: Apache-2.0
# Installs Agentcrowsnest for the current user from this folder: a git clone, or a binary release (get.sh unpacks one
# and runs this). Safe to run again (e.g. after moving the repo, or after an update).
#   0. moves an install from before the rename (claude-settings / agent overview) to the new names
#   1. links this clone as ~/.local/share/agentcrowsnest/current and the command as ~/.local/bin/agentcrowsnest
#   2. if Claude Code is installed: one import line in ~/.claude/CLAUDE.md (your own instructions stay as they are),
#      and the ai-exchange and agent status hooks in ~/.claude/settings.json (other settings and hooks stay)
#   3. if Codex CLI is installed: the agent status hooks in ~/.codex/hooks.json and a block in ~/.codex/AGENTS.md
#      that points Codex to the rules
#   4. if GitHub Copilot CLI is installed: its own hooks file ~/.copilot/hooks/agentcrowsnest.json and a block
#      in ~/.copilot/copilot-instructions.md that points Copilot to the rules
# Nothing needs Claude Code: each agent is set up only when it is installed.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PY="$REPO/python/bin/python3"            # a binary release brings its own Python
[ -x "$PY" ] || PY="$(command -v python3 || true)"
SHARE="$HOME/.local/share/agentcrowsnest"
CURRENT="$SHARE/current"                 # this folder: the clone, or the release's version folder
BIN_DIR="$HOME/.local/bin"
CMD_LINK="$BIN_DIR/agentcrowsnest"
CLAUDE_DIR="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"
STAMP="$(date +%Y%m%d-%H%M%S)"

# Hooks and agents reach everything through these two links, so moving the clone only needs this script again.
CMD='$HOME/.local/bin/agentcrowsnest'
RULES='~/.local/share/agentcrowsnest/current/app/rules.md'
IMPORT="@$RULES"
HOOK_CMD="f=\"$CMD\"; if [ -x \"\$f\" ]; then \"\$f\" folder-hook; else echo \"Agentcrowsnest: \$f not found. Install Agentcrowsnest again (see its README).\" >&2; exit 1; fi"
# The agent status hook never stops the agent: if the command (or its Python) is missing, it does nothing.
STATUS_CMD="f=\"$CMD\"; [ -x \"\$f\" ] && \"\$f\" hook claude; exit 0"

echo "Installing Agentcrowsnest from $REPO"
if [ -z "$PY" ]; then
  echo "  python3 not found. Install it (on a Mac: xcode-select --install), or use the binary release instead (see README)."
  exit 1
fi

# 0. From before the rename: the state folder (plans database, remote dashboard PIN and devices, sessions) moves to
#    its new name, and the old name stays as a link to it, so a helper or session that still runs the old code keeps
#    working.
STATE_BASE="$HOME/.local/state"
if [ -z "${AGENTCROWSNEST_STATE:-}${AGENT_OVERVIEW_STATE:-}" ] && [ -d "$STATE_BASE/agent-overview" ] \
    && [ ! -L "$STATE_BASE/agent-overview" ] && [ ! -e "$STATE_BASE/agentcrowsnest" ]; then
  mv "$STATE_BASE/agent-overview" "$STATE_BASE/agentcrowsnest"
  ln -s agentcrowsnest "$STATE_BASE/agent-overview"
  echo "  moved $STATE_BASE/agent-overview to $STATE_BASE/agentcrowsnest (your plans, PIN and settings came along)"
fi

# 1. The links: ~/.local/share/agentcrowsnest/current (this folder) and ~/.local/bin/agentcrowsnest (the command).
mkdir -p "$SHARE" "$BIN_DIR"
if [ -e "$CURRENT" ] && [ ! -L "$CURRENT" ]; then
  mv "$CURRENT" "$CURRENT.backup-$STAMP"
  echo "  moved an existing $CURRENT to $CURRENT.backup-$STAMP"
fi
ln -sfn "$REPO" "$CURRENT"
echo "  linked $CURRENT -> $REPO"
if [ -e "$CMD_LINK" ] && [ ! -L "$CMD_LINK" ]; then
  mv "$CMD_LINK" "$CMD_LINK.backup-$STAMP"
  echo "  moved an existing $CMD_LINK to $CMD_LINK.backup-$STAMP"
fi
ln -sfn "$CURRENT/app/bin/agentcrowsnest" "$CMD_LINK"
chmod +x "$REPO/app/bin/agentcrowsnest" "$REPO/app/agentcrowsnest.py" "$REPO/app/hooks/ai-exchange.sh" "$REPO/app/hooks/agent-status.py"
echo "  linked $CMD_LINK -> the agentcrowsnest command"
case ":$PATH:" in
  *":$BIN_DIR:"*) PATH_NOTE="" ;;
  *) PATH_NOTE=" To type agentcrowsnest anywhere, add $BIN_DIR to your PATH (the hooks don't need it)." ;;
esac
# Links from earlier versions (~/.claude/agentcrowsnest, and ~/.claude/claude-settings from before the rename) stay,
# pointing to this clone's app/ folder, so sessions that started before this install keep working. They aren't
# made any more; delete them whenever you like.
for OLD in "$CLAUDE_DIR/agentcrowsnest" "$CLAUDE_DIR/claude-settings"; do
  if [ -L "$OLD" ]; then
    ln -sfn "$REPO/app" "$OLD"
    echo "  kept $OLD (from an earlier version) as a link, for sessions that started before this install"
  fi
done

# 2. Claude Code, if it's installed: the rules (an import line) and the hooks.
if command -v claude >/dev/null 2>&1 || [ -d "$CLAUDE_DIR" ]; then
  mkdir -p "$CLAUDE_DIR"
  CLAUDE_MD="$CLAUDE_DIR/CLAUDE.md"
  touch "$CLAUDE_MD"
  COMMENT='# Agentcrowsnest: ai-exchange folder and plan page (https://github.com/mertsenyurt/agentcrowsnest)'
  # Keep the comment line above the import up to date, and turn an import from an earlier version into the new one
  # (in the same place).
  "$PY" - "$CLAUDE_MD" "$COMMENT" "$IMPORT" <<'PY' 2>/dev/null || true
import re, sys
path, comment, imp = sys.argv[1], sys.argv[2], sys.argv[3]
text = open(path).read()
new = re.sub(r"^# (claude-settings|Agentcrowsnest): .*$", lambda m: comment, text, flags=re.M)
new = re.sub(r"^@\S*/(claude-settings|agentcrowsnest)/CLAUDE\.md$", lambda m: imp, new, flags=re.M)
lines, seen = [], False
for line in new.split("\n"):  # one import only, if both were there
    if line == imp:
        if seen:
            continue
        seen = True
    lines.append(line)
new = "\n".join(lines)
if new != text:
    open(path, "w").write(new)
PY
  if grep -qxF "$IMPORT" "$CLAUDE_MD"; then
    echo "  $CLAUDE_MD imports the rules"
  else
    [ -s "$CLAUDE_MD" ] && printf '\n' >> "$CLAUDE_MD"
    printf '%s\n%s\n' "$COMMENT" "$IMPORT" >> "$CLAUDE_MD"
    echo "  added the import line to $CLAUDE_MD"
  fi

  SETTINGS="$CLAUDE_DIR/settings.json"
  [ -f "$SETTINGS" ] && cp "$SETTINGS" "$SETTINGS.backup-$STAMP"
  "$PY" - "$SETTINGS" "$HOOK_CMD" "$STATUS_CMD" <<'PY'
import json, os, sys
path, command, status_command = sys.argv[1], sys.argv[2], sys.argv[3]
data = {}
if os.path.exists(path) and os.path.getsize(path) > 0:
    with open(path) as f:
        data = json.load(f)
hooks = data.setdefault("hooks", {})

def ours(entry):  # our hooks, from any version (scripts through the old links, or the agentcrowsnest command)
    return any(any(mark in (h.get("command") or "") for mark in ("agentcrowsnest/hooks/", "claude-settings/hooks/", "agent-status", "bin/agentcrowsnest"))
               for h in entry.get("hooks", []))

# Drop earlier versions of our hooks, keep every other hook.
for event in list(hooks):
    hooks[event] = [e for e in hooks[event] if not ours(e)]

hooks.setdefault("SessionStart", []).append(
    {"hooks": [{"type": "command", "command": command, "statusMessage": "Checking ai-exchange folder"}]})
# The overview: every event that changes whether the agent is working, needs you, or is waiting.
for event in ["SessionStart", "UserPromptSubmit", "PermissionRequest", "Notification",
              "PostToolUse", "PostToolUseFailure", "Stop", "StopFailure", "SessionEnd"]:
    hooks.setdefault(event, []).append({"hooks": [{"type": "command", "command": status_command, "timeout": 10}]})

for event in [e for e, v in hooks.items() if not v]:
    del hooks[event]
with open(path, "w") as f:
    json.dump(data, f, indent=2)
    f.write("\n")
PY
  echo "  added the ai-exchange and agent status hooks to $SETTINGS (backup: $SETTINGS.backup-$STAMP, if it existed)"
  CLAUDE_NOTE=" Restart Claude Code (or open /hooks once) so it picks up the hooks."
else
  CLAUDE_NOTE=""
  echo "  Claude Code not found: skipped. After installing it, run: $CMD_LINK install"
fi

# 3. Codex CLI, if it's installed: the agent status hooks and the ai-exchange rules.
CODEX_DIR="${CODEX_HOME:-$HOME/.codex}"
if command -v codex >/dev/null 2>&1 || [ -d "$CODEX_DIR" ]; then
  mkdir -p "$CODEX_DIR"
  CODEX_HOOKS="$CODEX_DIR/hooks.json"
  CODEX_STATUS_CMD="f=\"$CMD\"; [ -x \"\$f\" ] && \"\$f\" hook codex; exit 0"
  [ -f "$CODEX_HOOKS" ] && cp "$CODEX_HOOKS" "$CODEX_HOOKS.backup-$STAMP"
  "$PY" - "$CODEX_HOOKS" "$CODEX_STATUS_CMD" <<'PY'
import json, os, sys
path, command = sys.argv[1], sys.argv[2]
data = {}
if os.path.exists(path) and os.path.getsize(path) > 0:
    with open(path) as f:
        data = json.load(f)
hooks = data.setdefault("hooks", {})
for event in list(hooks):  # drop earlier versions of our hook, keep every other hook
    hooks[event] = [e for e in hooks[event] if not any(m in (h.get("command") or "") for m in ("agent-status", "bin/agentcrowsnest") for h in e.get("hooks", []))]
for event in ["SessionStart", "UserPromptSubmit", "PermissionRequest", "PostToolUse", "Stop", "Interrupt", "SessionEnd"]:
    hooks.setdefault(event, []).append({"hooks": [{"type": "command", "command": command, "timeout": 3 if event in ("SessionEnd", "Interrupt") else 10}]})
for event in [e for e, v in hooks.items() if not v]:
    del hooks[event]
with open(path, "w") as f:
    json.dump(data, f, indent=2)
    f.write("\n")
PY
  echo "  added the agent status hooks to $CODEX_HOOKS (backup: $CODEX_HOOKS.backup-$STAMP, if it existed)"

  # Codex has no import line like CLAUDE.md, so AGENTS.md gets a marked block that points to the same rules file.
  AGENTS_MD="$CODEX_DIR/AGENTS.md"
  touch "$AGENTS_MD"
  "$PY" - "$AGENTS_MD" "$RULES" <<'PY'
import re, sys
path, rules = sys.argv[1], sys.argv[2]
start, end = "<!-- agentcrowsnest: start -->", "<!-- agentcrowsnest: end -->"
block = f"""{start}
# Agentcrowsnest: ai-exchange folder and plan page (https://github.com/mertsenyurt/agentcrowsnest)

At the start of every session, read `{rules}` and follow it in this project.
{end}"""
text = open(path).read()
pattern = re.compile(r"<!-- (agentcrowsnest|claude-settings): start -->.*?<!-- (agentcrowsnest|claude-settings): end -->", re.S)
found = pattern.search(text)  # our block, also from before the rename: replaced where it is (and any second copy dropped)
if found:
    text = text[:found.start()] + block + pattern.sub("", text[found.end():])
else:
    text = (text.rstrip("\n") + "\n\n" if text.strip() else "") + block + "\n"
open(path, "w").write(text)
PY
  echo "  added the ai-exchange rules to $AGENTS_MD"
  CODEX_NOTE=" In Codex, type /hooks once and trust the new hooks (Codex skips new hooks until you do)."
else
  CODEX_NOTE=""
  echo "  Codex CLI not found: skipped. After installing it, run: $CMD_LINK install"
fi

# 4. GitHub Copilot CLI, if it's installed: a hooks file of our own and the rules in its personal instructions.
COPILOT_DIR="${COPILOT_HOME:-$HOME/.copilot}"
if command -v copilot >/dev/null 2>&1 || [ -d "$COPILOT_DIR" ]; then
  mkdir -p "$COPILOT_DIR/hooks"
  COPILOT_STATUS_CMD="f=\"$CMD\"; [ -x \"\$f\" ] && \"\$f\" hook copilot; exit 0"
  COPILOT_FOLDER_CMD="f=\"$CMD\"; [ -x \"\$f\" ] && \"\$f\" folder-hook copilot; exit 0"
  "$PY" - "$COPILOT_DIR/hooks/agentcrowsnest.json" "$COPILOT_STATUS_CMD" "$COPILOT_FOLDER_CMD" <<'PY'
import json, sys
path, status, folder = sys.argv[1:4]
# Event names as in Claude Code: Copilot then sends Claude Code's fields (session_id, hook_event_name, cwd).
hooks = {event: [{"type": "command", "bash": status, "timeoutSec": 3 if event == "SessionEnd" else 10}]
         for event in ["SessionStart", "UserPromptSubmit", "PermissionRequest", "Notification", "PostToolUse",
                       "PostToolUseFailure", "Stop", "SessionEnd"]}
hooks["SessionStart"].insert(0, {"type": "command", "bash": folder, "timeoutSec": 10})
with open(path, "w") as f:
    json.dump({"version": 1, "hooks": hooks}, f, indent=2)
    f.write("\n")
PY
  echo "  added the agent status hooks to $COPILOT_DIR/hooks/agentcrowsnest.json"
  COPILOT_MD="$COPILOT_DIR/copilot-instructions.md"
  touch "$COPILOT_MD"
  "$PY" - "$COPILOT_MD" "$RULES" <<'PY'
import re, sys
path, rules = sys.argv[1], sys.argv[2]
start, end = "<!-- agentcrowsnest: start -->", "<!-- agentcrowsnest: end -->"
block = f"""{start}
# Agentcrowsnest: ai-exchange folder and plan page (https://github.com/mertsenyurt/agentcrowsnest)

At the start of every session, read `{rules}` and follow it in this project.
{end}"""
text = open(path).read()
pattern = re.compile(r"<!-- agentcrowsnest: start -->.*?<!-- agentcrowsnest: end -->", re.S)
found = pattern.search(text)
if found:
    text = text[:found.start()] + block + pattern.sub("", text[found.end():])
else:
    text = (text.rstrip("\n") + "\n\n" if text.strip() else "") + block + "\n"
open(path, "w").write(text)
PY
  echo "  added the ai-exchange rules to $COPILOT_MD"
  COPILOT_NOTE=" Restart running Copilot CLI sessions too."
else
  COPILOT_NOTE=""
  echo "  GitHub Copilot CLI not found: skipped. After installing it, run: $CMD_LINK install"
fi

echo
echo "Done.$CLAUDE_NOTE$CODEX_NOTE$COPILOT_NOTE$PATH_NOTE"
echo "Agentcrowsnest: http://localhost:47800 (its helper starts with your next agent session, or now with: $CMD_LINK open)."

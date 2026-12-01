#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 Mert Şenyurt
# SPDX-License-Identifier: Apache-2.0
# Removes Agentcrowsnest again (from a git clone, or as `agentcrowsnest uninstall` from a binary release):
#   - the links ~/.local/share/agentcrowsnest/current and ~/.local/bin/agentcrowsnest (and from earlier versions
#     ~/.claude/agentcrowsnest and ~/.claude/claude-settings)
#   - the import line in ~/.claude/CLAUDE.md and the hooks in ~/.claude/settings.json; for Codex CLI the hooks in
#     ~/.codex/hooks.json and the block in ~/.codex/AGENTS.md; for Copilot CLI its hooks file and instructions block
#   - the overview helper (stopped) and its status files in ~/.local/state/agentcrowsnest
#   - the binary release's version folders in ~/.local/share/agentcrowsnest (last; a git clone is never touched)
# The plans database (plans.db in the state folder) stays: it holds all your plans and is used again when you install
# Agentcrowsnest again. Your projects' ai-exchange/ folders are left alone. Old and new names are both removed.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PY="$HERE/python/bin/python3"            # a binary release brings its own Python
[ -x "$PY" ] || PY="$(command -v python3 || true)"
CLAUDE_DIR="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"
SHARE="$HOME/.local/share/agentcrowsnest"
for LINK in "$HOME/.local/bin/agentcrowsnest" "$SHARE/current" "$CLAUDE_DIR/agentcrowsnest" "$CLAUDE_DIR/claude-settings"; do
  if [ -L "$LINK" ]; then rm "$LINK" && echo "  removed the link $LINK"; fi
done

CLAUDE_MD="$CLAUDE_DIR/CLAUDE.md"
if [ -f "$CLAUDE_MD" ]; then
  grep -v -E -e '^@.*/(agentcrowsnest|claude-settings)/CLAUDE\.md$' -e '^@.*/agentcrowsnest/current/app/rules\.md$' -e '^# (Agentcrowsnest|claude-settings): ' "$CLAUDE_MD" > "$CLAUDE_MD.tmp" || true
  mv "$CLAUDE_MD.tmp" "$CLAUDE_MD"
  echo "  removed the import line from $CLAUDE_MD"
fi

SETTINGS="$CLAUDE_DIR/settings.json"
if [ -f "$SETTINGS" ] && [ -n "$PY" ]; then
  "$PY" - "$SETTINGS" <<'PY'
import json, sys
path = sys.argv[1]
with open(path) as f:
    data = json.load(f)
hooks = data.get("hooks", {})
def ours(entry):  # our hooks run scripts from our link (any version, either name, any script name)
    return any(any(mark in (h.get("command") or "") for mark in ("agentcrowsnest/hooks/", "claude-settings/hooks/", "agent-status", "bin/agentcrowsnest"))
               for h in entry.get("hooks", []))
for event in list(hooks):
    hooks[event] = [e for e in hooks[event] if not ours(e)]
    if not hooks[event]:
        del hooks[event]
if not hooks:
    data.pop("hooks", None)
with open(path, "w") as f:
    json.dump(data, f, indent=2)
    f.write("\n")
PY
  echo "  removed the hooks from $SETTINGS"
fi

# Codex CLI: our hooks in hooks.json and our block in AGENTS.md.
CODEX_DIR="${CODEX_HOME:-$HOME/.codex}"
if [ -f "$CODEX_DIR/hooks.json" ] && [ -n "$PY" ]; then
  "$PY" - "$CODEX_DIR/hooks.json" <<'PY'
import json, sys
path = sys.argv[1]
with open(path) as f:
    data = json.load(f)
hooks = data.get("hooks", {})
for event in list(hooks):
    hooks[event] = [e for e in hooks[event] if not any(m in (h.get("command") or "") for m in ("agent-status", "bin/agentcrowsnest") for h in e.get("hooks", []))]
    if not hooks[event]:
        del hooks[event]
if not hooks:
    data.pop("hooks", None)
if data:
    with open(path, "w") as f:
        json.dump(data, f, indent=2)
        f.write("\n")
else:
    import os
    os.remove(path)  # nothing left: the file only held our hooks
PY
  echo "  removed the hooks from $CODEX_DIR/hooks.json"
fi
if [ -f "$CODEX_DIR/AGENTS.md" ] && [ -n "$PY" ]; then
  "$PY" - "$CODEX_DIR/AGENTS.md" <<'PY'
import re, sys
path = sys.argv[1]
text = open(path).read()
text = re.sub(r"\n*<!-- (agentcrowsnest|claude-settings): start -->.*?<!-- (agentcrowsnest|claude-settings): end -->\n?", "\n", text, flags=re.S).strip("\n")
if text:
    open(path, "w").write(text + "\n")
else:
    import os
    os.remove(path)  # nothing left: the file only held our block
PY
  echo "  removed the ai-exchange rules from $CODEX_DIR/AGENTS.md"
fi

# GitHub Copilot CLI: our hooks file and our block in its personal instructions.
COPILOT_DIR="${COPILOT_HOME:-$HOME/.copilot}"
if [ -f "$COPILOT_DIR/hooks/agentcrowsnest.json" ]; then
  rm -f "$COPILOT_DIR/hooks/agentcrowsnest.json"
  echo "  removed $COPILOT_DIR/hooks/agentcrowsnest.json"
fi
if [ -f "$COPILOT_DIR/copilot-instructions.md" ] && [ -n "$PY" ]; then
  "$PY" - "$COPILOT_DIR/copilot-instructions.md" <<'PY'
import os, re, sys
path = sys.argv[1]
text = open(path).read()
new = re.sub(r"\n*<!-- agentcrowsnest: start -->.*?<!-- agentcrowsnest: end -->\n?", "\n", text, flags=re.S).strip("\n")
if new != text.strip("\n"):
    if new:
        open(path, "w").write(new + "\n")
    else:
        os.remove(path)  # nothing left: the file only held our block
    print(f"  removed the ai-exchange rules from {path}")
PY
fi

# The helper: stop it if it runs, and remove the status files (they only describe running sessions).
PORT="${AGENTCROWSNEST_PORT:-${AGENT_OVERVIEW_PORT:-47800}}"
HELPER_PID=$("$PY" - "$PORT" 2>/dev/null <<'PY' || true
import http.client, json, sys
port = int(sys.argv[1])
conn = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
conn.request("GET", "/api/health", headers={"Host": f"127.0.0.1:{port}"})
d = json.loads(conn.getresponse().read())
print(d["pid"] if d.get("app") in ("agentcrowsnest", "agent-overview") else "")
PY
)
if [ -n "$HELPER_PID" ]; then kill "$HELPER_PID" 2>/dev/null && echo "  stopped the Agentcrowsnest helper"; fi
# The old state folder's name is only a link to the new one after the move (install.sh).
if [ -z "${AGENTCROWSNEST_STATE:-}${AGENT_OVERVIEW_STATE:-}" ] && [ -L "$HOME/.local/state/agent-overview" ]; then
  rm "$HOME/.local/state/agent-overview"
fi
STATE_DIR="${AGENTCROWSNEST_STATE:-${AGENT_OVERVIEW_STATE:-}}"
if [ -z "$STATE_DIR" ]; then
  STATE_DIR="$HOME/.local/state/agentcrowsnest"
  [ -d "$STATE_DIR" ] || STATE_DIR="$HOME/.local/state/agent-overview"
fi
if [ -d "$STATE_DIR" ]; then
  # Everything except the plans database (plans.db, with its -wal/-shm files while it is open).
  find "$STATE_DIR" -mindepth 1 -maxdepth 1 ! -name 'plans.db' ! -name 'plans.db-wal' ! -name 'plans.db-shm' -exec rm -rf {} +
  echo "  removed the agent status files in $STATE_DIR"
  if [ -f "$STATE_DIR/plans.db" ]; then
    echo "  kept your plans: $STATE_DIR/plans.db (delete it yourself if you don't need them any more)"
  else
    rmdir "$STATE_DIR" 2>/dev/null || true
  fi
fi

# Last, the binary release's version folders (also the one this script runs from: the shell keeps reading the open file after it is deleted).
if [ -d "$SHARE" ]; then
  for VERSION_DIR in "$SHARE"/[0-9]*; do
    [ -d "$VERSION_DIR" ] || continue
    NAME="$(basename "$VERSION_DIR")"
    case "${NAME%.old}" in *[!0-9.]*) continue ;; esac   # only <version> and <version>.old, nothing else of yours
    rm -rf "$VERSION_DIR" && echo "  removed $VERSION_DIR"
  done
  rmdir "$SHARE" 2>/dev/null || true
fi

echo "Done. Restart your agents (Claude Code, Codex, Copilot) so they stop running the hooks."

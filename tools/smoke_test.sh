#!/bin/sh
# SPDX-FileCopyrightText: 2026 Mert Şenyurt
# SPDX-License-Identifier: Apache-2.0
# Smoke test of an unpacked binary release: tools/smoke_test.sh path/to/agentcrowsnest-<version>-<platform>
# Uses a throwaway state folder and port, so it never touches a real install. Exits non-zero on the first problem.
set -eu
rel="$(cd "$1" && pwd -P)"
cmd="$rel/app/bin/agentcrowsnest"
tmp="$(mktemp -d)"
export AGENTCROWSNEST_STATE="$tmp/state" AGENTCROWSNEST_PORT=47899 AGENTCROWSNEST_UPDATE_CHECK=off
trap 'kill "$helper" 2>/dev/null || true; rm -rf "$tmp"' EXIT
helper=""

echo "== the command runs with the bundled Python"
sh -x "$cmd" version 2>&1 | grep -q "^+ exec $rel/app/../python/bin/python3 " || { echo "not the bundled Python"; exit 1; }
"$cmd" version
"$rel/python/bin/python3" -c "import sqlite3, ssl, json, http.server; print('python', __import__('sys').version.split()[0])"

echo "== plans"
mkdir -p "$tmp/project"
cd "$tmp/project"
"$cmd" plans add-plan "Smoke test" --step "One" >/dev/null
"$cmd" plans start-step smoke-test 1 >/dev/null
"$cmd" plans | grep -q "Smoke test" || { echo "plans: plan not found"; exit 1; }
"$cmd" plans --help | head -1 | grep -q "agentcrowsnest plans"

echo "== hooks"
printf '{"hook_event_name":"UserPromptSubmit","session_id":"smoke","cwd":"%s","prompt":"hi"}' "$tmp/project" | "$cmd" hook claude >/dev/null
ls "$tmp/state/sessions" | grep -q . || { echo "hook: no session file"; exit 1; }
rm -rf "$tmp/project/ai-exchange"
CLAUDE_PROJECT_DIR="$tmp/project" "$cmd" folder-hook >/dev/null
[ -d "$tmp/project/ai-exchange" ] || { echo "folder-hook: no ai-exchange/"; exit 1; }

if [ "$(uname -s)" = Linux ]; then
  echo "== Linux: finding Codex, Terminal and Start buttons"
  "$rel/python/bin/python3" - "$rel/app" <<'PY'
import sys
app = sys.argv[1]
sys.path[:0] = [app + "/hooks", app + "/overview"]
import agentprocs, focus, start
assert isinstance(agentprocs.codex_terminals(), list)
cwd, env = agentprocs._details_linux(__import__("os").getpid())
assert cwd and set(env) == set(agentprocs.ENV_KEYS), (cwd, env)
assert focus.kind({"tty": "/dev/pts/1"}) is None and focus.kind({"tmux_pane": "%1", "tty": "/dev/pts/1"}) == "tab"
for call in (lambda: focus.focus({"terminal": {"tty": "/dev/pts/1", "app": "gnome-terminal"}}),
             lambda: start.start(app, "claude")):
    try:
        call()
        raise SystemExit("expected a clear message")
    except focus.FocusError as e:
        print("  ok:", e)
PY
fi

echo "== overview helper"
"$cmd" overview >"$tmp/helper.log" 2>&1 &
helper=$!
ok=""
for i in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20; do
  if curl -fs -o /dev/null "http://localhost:47899/"; then ok=1; break; fi
  sleep 0.5
done
[ -n "$ok" ] || { echo "overview: no answer"; cat "$tmp/helper.log"; exit 1; }
echo "all good"

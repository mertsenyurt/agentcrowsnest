#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 Mert Şenyurt
# SPDX-License-Identifier: Apache-2.0
# SessionStart hook: makes sure the project has an ai-exchange/ folder.
# Skips the home folder and / (where Claude Code is often started outside a project).
# When it had to create the folder, it tells Claude, so Claude can explain the folder in the project's README.
# Never fails the session: every problem just exits quietly.

dir="${CLAUDE_PROJECT_DIR:-$PWD}"
if [ "$dir" = "$HOME" ] || [ "$dir" = "/" ]; then exit 0; fi
if [ -d "$dir/ai-exchange" ]; then exit 0; fi
mkdir -p "$dir/ai-exchange" 2>/dev/null || exit 0

if [ "$1" = "copilot" ]; then  # Copilot CLI reads a plain additionalContext
  cat <<'JSON'
{"additionalContext":"The ai-exchange/ folder did not exist in this project and was just created by the SessionStart hook. Following the Agentcrowsnest rules (~/.local/share/agentcrowsnest/current/app/rules.md), add the short ai-exchange section to the project's README at the next good moment, and tell the user in one line."}
JSON
  exit 0
fi

cat <<'JSON'
{"hookSpecificOutput":{"hookEventName":"SessionStart","additionalContext":"The ai-exchange/ folder did not exist in this project and was just created by the SessionStart hook. Following the Agentcrowsnest rules (~/.local/share/agentcrowsnest/current/app/rules.md), add the short ai-exchange section to the project's README at the next good moment, and tell the user in one line."}}
JSON
exit 0

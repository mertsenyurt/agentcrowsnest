# SPDX-FileCopyrightText: 2026 Mert Şenyurt
# SPDX-License-Identifier: Apache-2.0
"""Agentcrowsnest's names: settings from the environment, the state folder and the helper's id.

Before the rename the tool was called claude-settings and its overview "agent overview". The old names still work:
AGENT_OVERVIEW_* and CLAUDE_SETTINGS_UPDATE_* variables are read when the AGENTCROWSNEST_* one isn't set, and the old
state folder (~/.local/state/agent-overview) is used until install.sh has moved it to ~/.local/state/agentcrowsnest.
"""
import os
from pathlib import Path

APP = "agentcrowsnest"                 # the helper's id in /api/health
APPS = (APP, "agent-overview")         # ours, also a helper from before the rename that still runs
STATE_NAME = "agentcrowsnest"
OLD_STATE_NAME = "agent-overview"


def env(name, default=None):
    """AGENTCROWSNEST_<name>, else the variable's name from before the rename, else default."""
    for prefix in ("AGENTCROWSNEST_", "AGENT_OVERVIEW_", "CLAUDE_SETTINGS_"):
        value = os.environ.get(prefix + name)
        if value:
            return value
    return default


def state_dir():
    """The state folder: sessions, the plans database, settings. The old folder only while the new one isn't there."""
    chosen = env("STATE")
    if chosen:
        return Path(chosen)
    base = Path.home() / ".local/state"
    new, old = base / STATE_NAME, base / OLD_STATE_NAME
    return old if old.is_dir() and not new.is_dir() else new

# SPDX-FileCopyrightText: 2026 Mert Şenyurt
# SPDX-License-Identifier: Apache-2.0
"""Was the turn of a Claude Code session stopped by the user?

Stopping a reply (Esc, or the app's stop button) fires no Stop event. In a terminal, Claude Code's idle notice corrects
the status a minute later; the Claude desktop app doesn't send one, so the card would stay green. The session's
transcript does say it: its last message is then "[Request interrupted by user]" (or "... for tool use]").

stopped_at() only looks at the end of the transcript, and again only when the file changed.
"""
import json
import os

TAIL = 128 * 1024  # bytes read from the end
MARK = "[Request interrupted by user"
LOCAL = ("<command-name>", "<command-message>", "<local-command")  # /model and the like: no message to the agent
_cache = {}  # transcript -> ((mtime, size), time of the interruption or None)


def stopped_at(record):
    """When the user stopped this session's current turn ("2026-12-01T16:28:15Z"), or None."""
    path = record.get("transcript")
    if record.get("agent") != "claude" or record.get("status") not in ("working", "needs-you") or not isinstance(path, str):
        return None
    try:
        info = os.stat(path)
        stamp = (info.st_mtime_ns, info.st_size)
        hit = _cache.get(path)
        if not hit or hit[0] != stamp:
            if len(_cache) > 200:
                _cache.clear()
            hit = _cache[path] = (stamp, _last_interruption(path, info.st_size))
    except OSError:
        return None
    # A new prompt may reach the hook before the transcript: an interruption before it is an old one.
    return hit[1] if hit[1] and hit[1] >= (record.get("turn") or "") else None


def _last_interruption(path, size):
    with open(path, "rb") as f:
        f.seek(max(0, size - TAIL))
        lines = f.read().splitlines()
    if size > TAIL:
        lines = lines[1:]  # the first one is cut off
    for line in reversed(lines):
        try:
            entry = json.loads(line)
        except ValueError:
            continue  # being written
        if not isinstance(entry, dict) or entry.get("type") not in ("user", "assistant") or entry.get("isSidechain") or entry.get("isMeta"):
            continue
        content = (entry.get("message") or {}).get("content")
        if isinstance(content, list):
            content = next((b.get("text") for b in content if isinstance(b, dict) and b.get("type") == "text"), None)
        text = content if entry["type"] == "user" and isinstance(content, str) else ""
        if text.startswith(LOCAL):
            continue
        when = entry.get("timestamp")
        return when[:19] + "Z" if text.startswith(MARK) and isinstance(when, str) and len(when) >= 19 else None
    return None

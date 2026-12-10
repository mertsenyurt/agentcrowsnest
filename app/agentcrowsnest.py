#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Mert Şenyurt
# SPDX-License-Identifier: Apache-2.0
"""agentcrowsnest: the one command for everything Agentcrowsnest does.

    agentcrowsnest plans [...]            read and change the plans (the same as plans/plans.py)
    agentcrowsnest hook [AGENT]           the agent status hook (claude, codex or copilot; hooks/agent-status.py)
    agentcrowsnest folder-hook [AGENT]    the SessionStart hook that makes the ai-exchange/ folder (hooks/ai-exchange.sh)
    agentcrowsnest overview               run the overview helper in the foreground (overview/server.py)
    agentcrowsnest open                   open the overview in the browser (starts the helper if needed;
                                          over SSH: prints the tunnel command instead)
    agentcrowsnest connect [user@]server  open an SSH tunnel to a server's overview and open it in the browser
    agentcrowsnest update [--check]       update now, like the overview's Update button (--check: only look)
    agentcrowsnest install / uninstall    set Agentcrowsnest up for this user, or remove it again
    agentcrowsnest version                this version and commit

It runs from a git clone (python3 app/agentcrowsnest.py, or app/bin/agentcrowsnest) and from a binary release
(the same files with their own Python). Each command runs the same script it always has, so the scripts can still be
run directly too. Only the standard library; Python 3.9 or newer.
"""
import os
import runpy
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent          # the app/ folder (reached through ~/.local/share/agentcrowsnest/current)
REPO = HERE.parent                              # a git clone; install.sh and uninstall.sh live here

SCRIPTS = {
    "plans": HERE / "plans" / "plans.py",
    "hook": HERE / "hooks" / "agent-status.py",
    "overview": HERE / "overview" / "server.py",
}

USAGE = __doc__.split("\n\n")[1]


def run_script(path, args, name):
    """Run one of our scripts as if it was started directly (its __main__ block runs, with these arguments)."""
    sys.argv = [name, *args]
    runpy.run_path(str(path), run_name="__main__")
    return 0


def folder_hook(args):
    """The ai-exchange SessionStart hook. It never fails a session, so a problem just ends quietly."""
    try:
        return subprocess.run(["bash", str(HERE / "hooks" / "ai-exchange.sh"), *args]).returncode
    except OSError:
        return 0


def updater():
    sys.path.insert(0, str(HERE / "hooks"))
    import update_check
    return update_check


def version():
    found = updater().installed() or {}
    commit = f" ({found['commit']})" if found.get("commit") else ""
    print(f"Agentcrowsnest {found.get('version') or '(no version)'}{commit}")
    return 0


def update(args):
    up = updater()
    if (up.names.env("UPDATE_CHECK") or "").lower() in ("off", "0", "no", "false"):
        print("The update check is turned off (AGENTCROWSNEST_UPDATE_CHECK).")
        return 1
    if "--check" in args:
        result = up.check_now(wait=True) or {}
        status = result.get("status")
        if status == "available":
            new = f" {result['new_version']}" if result.get("new_version") else ""
            print(f"Version{new} is available ({result.get('changes', result.get('behind'))} changes). "
                  "Run agentcrowsnest update to install it.")
        elif status == "up-to-date":
            print("Agentcrowsnest is up to date.")
        else:
            print(f"Couldn't check for updates: {result.get('reason') or status or 'unknown'}")
            return 1
        return 0
    result = up.apply() or {}
    if result.get("updated"):
        print(f"Updated to version {result.get('version') or '(unknown)'}.")
        return 0
    if result.get("status") == "up-to-date":
        print("Agentcrowsnest is up to date.")
        return 0
    print(f"Not updated: {result.get('reason') or result.get('status') or 'unknown'}")
    return 1


def setup_script(name, args):
    """install / uninstall. A git clone has install.sh and uninstall.sh; the binary's own setup comes later."""
    script = REPO / f"{name}.sh"
    if not script.is_file():
        print(f"agentcrowsnest {name} isn't available in this copy yet: run {name}.sh in your Agentcrowsnest clone.",
              file=sys.stderr)
        return 1
    return subprocess.run(["bash", str(script), *args]).returncode


def _ensure_helper(port):
    """Start the overview helper if it isn't running. Waits up to 6 s."""
    import urllib.request, time
    url = f"http://localhost:{port}/"
    try:
        urllib.request.urlopen(url, timeout=1).close()
        return
    except OSError:
        pass
    subprocess.Popen([sys.executable, str(SCRIPTS["overview"])], stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    for _ in range(30):
        time.sleep(0.2)
        try:
            urllib.request.urlopen(url, timeout=1).close()
            return
        except OSError:
            pass


def open_overview():
    """Open http://localhost:<port> in the browser, after starting the helper if it isn't running.
    Over SSH: prints the tunnel command instead of opening a browser."""
    sys.path.insert(0, str(HERE / "hooks"))
    import names, socket
    port = int(names.env("PORT") or 47800)
    _ensure_helper(port)
    if os.environ.get("SSH_CONNECTION") or os.environ.get("SSH_TTY"):
        local_port = port + 10
        hostname = socket.gethostname()
        print(f"Running over SSH. To open the overview on your laptop, forward port {port}:")
        print(f"  ssh -N -L {local_port}:127.0.0.1:{port} {hostname}")
        print(f"Then open: http://localhost:{local_port}/")
        print(f"(If {local_port} is taken, use any free port instead.)")
        print(f"Or on your laptop: agentcrowsnest connect {hostname}")
        return 0
    url = f"http://localhost:{port}/"
    opener = "open" if sys.platform == "darwin" else "xdg-open"
    try:
        subprocess.run([opener, url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass
    print(url)
    return 0


def connect_server(args):
    """agentcrowsnest connect [user@]server  — tunnel to a server's overview and open it in the browser."""
    import urllib.request, socket, time
    if not args or args[0].startswith("-"):
        print("usage: agentcrowsnest connect [user@]server", file=sys.stderr)
        return 1
    target = args[0]
    sys.path.insert(0, str(HERE / "hooks"))
    import names
    remote_port = int(names.env("PORT") or 47800)
    local_port = None
    for candidate in range(remote_port + 10, remote_port + 30):
        try:
            s = socket.socket()
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 0)
            s.bind(("127.0.0.1", candidate))
            s.close()
            local_port = candidate
            break
        except OSError:
            pass
    if local_port is None:
        print("agentcrowsnest connect: no free local port found", file=sys.stderr)
        return 1
    print(f"Tunnelling localhost:{local_port} → {target}:127.0.0.1:{remote_port} …")
    proc = subprocess.Popen(["ssh", "-N", "-L", f"{local_port}:127.0.0.1:{remote_port}", target],
                             stdin=subprocess.DEVNULL)
    url = f"http://localhost:{local_port}/"
    for _ in range(40):
        time.sleep(0.3)
        try:
            urllib.request.urlopen(url, timeout=1).close()
            break
        except OSError:
            pass
    else:
        proc.terminate()
        print("agentcrowsnest connect: couldn't reach the overview through the tunnel", file=sys.stderr)
        return 1
    opener = "open" if sys.platform == "darwin" else "xdg-open"
    try:
        subprocess.run([opener, url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass
    print(f"Overview: {url}  (Ctrl-C to close the tunnel)")
    try:
        proc.wait()
    except KeyboardInterrupt:
        proc.terminate()
        print("\nTunnel closed.")
    return 0


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    command, args = (argv[0], argv[1:]) if argv else ("help", [])
    if command == "plans":  # imported, so its help says "agentcrowsnest plans"
        sys.path.insert(0, str(HERE / "plans"))
        import plans
        return plans.main(args, prog="agentcrowsnest plans")
    if command in SCRIPTS:
        return run_script(SCRIPTS[command], args, f"agentcrowsnest {command}")
    if command == "folder-hook":
        return folder_hook(args)
    if command == "open":
        return open_overview()
    if command == "connect":
        return connect_server(args)
    if command == "update":
        return update(args)
    if command in ("install", "uninstall"):
        return setup_script(command, args)
    if command in ("version", "--version", "-V"):
        return version()
    if command in ("help", "--help", "-h"):
        print(f"usage: agentcrowsnest COMMAND [...]\n\n{USAGE}")
        return 0
    print(f"agentcrowsnest: unknown command {command!r}\n\n{USAGE}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())

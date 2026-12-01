# SPDX-FileCopyrightText: 2026 Mert Şenyurt
# SPDX-License-Identifier: Apache-2.0
"""Remote dashboard: a view-only overview for other devices on the same network (an iPad, a second computer).

Off by default. When switched on in Settings, the helper opens a second listener on the network (port 47801, or
the next free one) next to the local overview (which stays on 127.0.0.1 only). That listener serves only the
dashboard page and a trimmed status: project names and agent statuses, no folder paths, no agent messages, no
actions. Its handler is RemoteHandler in server.py; this module holds the settings and the trimming.

Settings live in remote.json in the state folder (readable only by you):

    {"enabled": true, "port": 47801, "pin": "4821", "gen": 3, "secret": "...", "wrong": 0,
     "devices": {"<id>": {"since": "...", "device": "iPad"}}}

Devices sign in once with the 4-digit PIN and get a cookie signed with "secret" for this PIN generation ("gen").
A new PIN raises gen, which signs out every device. Wrong PINs are slowed down (2 s each, one at a time), a
device is locked out for 15 minutes after 5 wrong PINs, and after 10 wrong PINs in total the login stays locked
until a new PIN is made: at most 10 of the 10,000 PINs can ever be tried.
"""
import hashlib
import hmac
import ipaddress
import json
import os
import secrets
import socket
import subprocess
import threading
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "hooks"))
import names  # noqa: E402  (../hooks/names.py)

MAX_WRONG = 10            # wrong PINs in total before the login locks until a new PIN
DEVICE_WRONG = 5          # wrong PINs from one address before it is locked out for a while
DEVICE_LOCK = 15 * 60     # seconds
WRONG_DELAY = float(names.env("PIN_DELAY") or 2.0)  # seconds before answering a wrong PIN
COOKIE_DAYS = 365

DEFAULT_PORT = int(names.env("REMOTE_PORT") or 47801)
PORT_TRIES = 20  # 47801 … 47820


def config_path(state_dir):
    return Path(state_dir) / "remote.json"


def load(state_dir):
    try:
        value = json.loads(config_path(state_dir).read_text())
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def save(state_dir, value):
    path = config_path(state_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".remote.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(value, indent=2) + "\n")
    os.chmod(tmp, 0o600)  # holds the PIN's hash and the login secret (step 2)
    os.replace(tmp, path)


def ports(config):
    """Ports to try, the remembered one first (so the address stays the same)."""
    first = config.get("port") if isinstance(config.get("port"), int) else DEFAULT_PORT
    out = [first] + [DEFAULT_PORT + i for i in range(PORT_TRIES)]
    return list(dict.fromkeys(p for p in out if 1024 < p < 65536))


def computer_name():
    """The name people know this computer by (macOS: System Settings → General → About → Name)."""
    try:
        out = subprocess.run(["scutil", "--get", "ComputerName"], capture_output=True, text=True, timeout=2)
        if out.returncode == 0 and out.stdout.strip():
            return out.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return socket.gethostname().split(".")[0] or "This computer"


def local_hostname():
    """The .local name other devices can usually reach (Bonjour), e.g. "Mates-MacBook.local"."""
    try:
        out = subprocess.run(["scutil", "--get", "LocalHostName"], capture_output=True, text=True, timeout=2)
        if out.returncode == 0 and out.stdout.strip():
            return out.stdout.strip() + ".local"
    except (OSError, subprocess.SubprocessError):
        pass
    name = socket.gethostname()
    return name if name.endswith(".local") else None


def lan_address():
    """This computer's address on the local network (the one used to reach the internet), or None.

    Connecting a UDP socket sends nothing; it only asks the system which address it would use."""
    for target in ("192.168.0.1", "10.0.0.1", "8.8.8.8"):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect((target, 9))
                ip = s.getsockname()[0]
            if ip and not ip.startswith("127."):
                return ip
        except OSError:
            continue
    return None


def urls(port):
    """Addresses to type on the other device, the most reliable first."""
    out = []
    ip = lan_address()
    if ip:
        out.append(f"http://{ip}:{port}")
    host = local_hostname()
    if host:
        out.append(f"http://{host}:{port}")
    return out


def trim(full):
    """The status the dashboard may see: what the agents are doing, nothing about this computer's files.

    Leaves out folder paths, the end of the agent's last reply (only whether it asks a question), terminal
    details, Start settings, update information and the installed version."""
    projects = []
    for p in full.get("projects", []):
        sessions = []
        for s in p.get("sessions", []):
            msg = (s.get("last_message") or "").rstrip()
            sessions.append({"id": s.get("id"), "agent": s.get("agent"), "status": s.get("status"),
                             "since": s.get("since"), "started": s.get("started"), "asks": msg.endswith("?")})
        plans = p.get("plans")
        projects.append({
            "id": p.get("id"),
            "name": p.get("name"),
            "agent": p.get("agent"),
            "agents": p.get("agents") or [],
            "missing": bool(p.get("missing")),
            "plans": {"modified": plans["modified"]} if plans else None,
            "sessions": sessions,
        })
    return {"app": full.get("app"), "version": full.get("version"), "now": full.get("now"), "remote": True,
            "projects": projects}


# ---------- PIN and device logins ----------

def ensure(config):
    """Settings with a login secret and a PIN (made the first time the dashboard is switched on)."""
    config = dict(config)
    if not isinstance(config.get("secret"), str) or len(config["secret"]) < 32:
        config["secret"] = secrets.token_hex(32)
    if not (isinstance(config.get("pin"), str) and len(config["pin"]) == 4 and config["pin"].isdigit()):
        config = new_pin(config)
    return config


def new_pin(config):
    """A new random PIN: signs out every device and unlocks the login."""
    gen = config.get("gen") if isinstance(config.get("gen"), int) else 0
    return {**config, "pin": f"{secrets.randbelow(10000):04d}", "gen": gen + 1, "wrong": 0, "devices": {}}


def _sign(config, text):
    return hmac.new(config["secret"].encode(), text.encode(), hashlib.sha256).hexdigest()


def cookie_name(config):
    """Different for every computer, so logins to two computers on one network don't mix."""
    return "agent_dashboard_" + _sign(config, "cookie-name")[:10]


def make_token(config, device):
    body = f"{config['gen']}.{device}"
    return f"{body}.{_sign(config, body)[:40]}"


def check_token(config, token):
    """The device id if the cookie is valid for the current PIN, else None."""
    try:
        gen, device, sig = (token or "").split(".")
    except ValueError:
        return None
    if gen != str(config.get("gen")) or not config.get("secret"):
        return None
    good = hmac.compare_digest(sig, _sign(config, f"{gen}.{device}")[:40])
    return device if good and device in (config.get("devices") or {}) else None


def device_label(user_agent):
    ua = user_agent or ""
    for key, name in (("iPad", "iPad"), ("iPhone", "iPhone"), ("Android", "Android device"), ("Macintosh", "Mac"),
                      ("Windows", "Windows PC"), ("Linux", "Linux computer")):
        if key in ua:
            return name
    return "Device"


def host_ok(host):
    """Only addresses and .local names: blocks websites that point their own domain at this computer
    (DNS rebinding) from even reaching the dashboard."""
    host = (host or "").strip()
    if host.startswith("["):
        name = host[1:host.find("]")] if "]" in host else ""
    else:
        name = host.rsplit(":", 1)[0] if host.count(":") == 1 else host
    name = name.rstrip(".").lower()
    if not name:
        return False
    try:
        ipaddress.ip_address(name)
        return True
    except ValueError:
        pass
    return name.endswith(".local") or ("." not in name and name.replace("-", "").isalnum())


class Guard:
    """Remembers wrong PINs per address (in memory) and lets only one PIN check run at a time."""

    def __init__(self):
        self.lock = threading.Lock()
        self.wrong = {}  # address -> (count, locked until)

    def locked_for(self, address):
        count, until = self.wrong.get(address, (0, 0))
        return max(0, int(until - time.time()))

    def failed(self, address):
        count, until = self.wrong.get(address, (0, 0))
        count += 1
        self.wrong[address] = (0, time.time() + DEVICE_LOCK) if count >= DEVICE_WRONG else (count, until)

    def passed(self, address):
        self.wrong.pop(address, None)

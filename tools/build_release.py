#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Mert Şenyurt
# SPDX-License-Identifier: Apache-2.0
"""Build the binary releases: one .tar.gz per platform with Agentcrowsnest and its own Python.

    python3 tools/build_release.py                    # every platform, into dist/
    python3 tools/build_release.py --platform macos-arm64 --out /tmp/dist

Each archive, agentcrowsnest-<platform>.tar.gz (no version in the name, so the newest one is always at
https://github.com/<repo>/releases/latest/download/agentcrowsnest-<platform>.tar.gz), holds one folder,
agentcrowsnest-<version>-<platform>/, laid out like a clone, so the code finds everything where it always does:

    app/             the app/ folder of this repo (the command is app/bin/agentcrowsnest)
    python/          Python from python-build-standalone (pinned below, checked against its SHA-256)
    install.sh, uninstall.sh   set it up for the user / remove it (they use python/ when it is there)
    get.sh           installs or updates from the releases (the Update button runs it for the new version)
    RELEASE.json     {"repo", "platform", "version"}: where updates come from (hooks/update_check.py)
    VERSION, LICENSE, NOTICE

app/bin/agentcrowsnest runs python/bin/python3 when it is there, else python3. Nothing is compiled: the
build only downloads Python and packs files, so every platform builds on any machine. SHA256SUMS next to the
archives lists their checksums (the install script checks them). Only the standard library.
"""
import argparse
import hashlib
import io
import json
import re
import subprocess
import time
import os
import shutil
import sys
import tarfile
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

# Python from https://github.com/astral-sh/python-build-standalone (install_only_stripped builds). To move to a
# newer one: change the release and version, and copy the four lines from that release's SHA256SUMS file.
PBS_RELEASE = "20261026"
PBS_PYTHON = "3.13.18"
PLATFORMS = {
    # our name: (python-build-standalone target, SHA-256 of its archive)
    "macos-arm64": ("aarch64-apple-darwin", "8392b6ea51d94391befb2c31ebe75463f045d0b69dfcf5e1bb3234e1f5fa3405"),
    "macos-x86_64": ("x86_64-apple-darwin", "7412c19d896c99431b74a18a5643e110449a7f9590fbab179c3e5ab27b9aa9e3"),
    "linux-x86_64": ("x86_64-unknown-linux-gnu", "df15fe60d3ff55bf9dcf25824b5572756bb8816ff93865a273d3301d7066a8b7"),
    "linux-arm64": ("aarch64-unknown-linux-gnu", "578d9da1983463ffb0c8c98ab0da2f18177f44069328eb0af847860c1eb05c3e"),
}
SKIP = {"__pycache__", ".DS_Store"}


def python_archive(target, sha256, cache):
    """The python-build-standalone archive for a target (downloaded once into cache), checked against sha256."""
    name = f"cpython-{PBS_PYTHON}+{PBS_RELEASE}-{target}-install_only_stripped.tar.gz"
    path = cache / name
    if not path.exists():
        url = f"https://github.com/astral-sh/python-build-standalone/releases/download/{PBS_RELEASE}/{urllib.request.quote(name)}"
        print(f"  downloading {name}")
        cache.mkdir(parents=True, exist_ok=True)
        part = path.with_suffix(".part")
        with urllib.request.urlopen(url, timeout=120) as answer, open(part, "wb") as out:
            shutil.copyfileobj(answer, out)
        part.rename(path)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest != sha256:
        path.unlink()
        raise SystemExit(f"build_release: {name} has SHA-256 {digest}, expected {sha256}. Deleted it; not building.")
    return path


def add_tree(tar, source, arcname):
    """Add a folder of this repo, leaving out caches and links; file
    modes (the executable bit) stay."""
    for root, dirs, files in os.walk(source):
        dirs[:] = sorted(d for d in dirs if d not in SKIP)
        rel = Path(root).relative_to(source)
        tar.add(root, arcname=str(Path(arcname) / rel), recursive=False, filter=clean)
        for f in sorted(files):
            if f not in SKIP and not f.endswith(".pyc") and not os.path.islink(os.path.join(root, f)):
                tar.add(os.path.join(root, f), arcname=str(Path(arcname) / rel / f), recursive=False, filter=clean)


def clean(info):
    """Owner and group of the files in the archive: neutral, not the builder's account."""
    info.uid = info.gid = 0
    info.uname = info.gname = ""
    return info


def add_text(tar, name, text):
    data = text.encode()
    info = clean(tarfile.TarInfo(name))
    info.size, info.mode, info.mtime = len(data), 0o644, int(time.time())
    tar.addfile(info, io.BytesIO(data))


def default_repo():
    """owner/name of the GitHub repository: GitHub Actions says it, else this clone's origin remote."""
    if os.environ.get("GITHUB_REPOSITORY"):
        return os.environ["GITHUB_REPOSITORY"]
    try:
        url = subprocess.run(["git", "-C", str(REPO), "remote", "get-url", "origin"], capture_output=True, text=True).stdout
        found = re.search(r"github\.com[:/]([^/\s]+/[^/\s]+?)(?:\.git)?\s*$", url)
        if found:
            return found.group(1)
    except OSError:
        pass
    return "mertsenyurt/agentcrowsnest"


def build(platform, version, out, cache, repo):
    target, sha256 = PLATFORMS[platform]
    top = f"agentcrowsnest-{version}-{platform}"
    archive = out / f"agentcrowsnest-{platform}.tar.gz"
    python = python_archive(target, sha256, cache)
    with tarfile.open(archive, "w:gz", compresslevel=9) as tar:
        tar.add(str(REPO / "app"), arcname=top, recursive=False, filter=clean)  # the top folder itself
        add_tree(tar, REPO / "app", f"{top}/app")
        for name in ("install.sh", "uninstall.sh", "get.sh", "LICENSE", "NOTICE"):
            if (REPO / name).exists():
                tar.add(str(REPO / name), arcname=f"{top}/{name}", filter=clean)
        add_text(tar, f"{top}/VERSION", version + "\n")
        add_text(tar, f"{top}/RELEASE.json", json.dumps({"repo": repo, "platform": platform, "version": version}) + "\n")
        with tarfile.open(python, "r:gz") as src:  # its members all start with python/
            for member in src.getmembers():
                if not (member.name == "python" or member.name.startswith("python/")):
                    raise SystemExit(f"build_release: unexpected path {member.name!r} in {python.name}")
                member = clean(member)
                member.name = f"{top}/{member.name}"
                if member.islnk():  # a hard link names another member of the archive
                    member.linkname = f"{top}/{member.linkname}"
                if member.isfile():
                    tar.addfile(member, src.extractfile(member))
                else:
                    tar.addfile(member)
    print(f"  {archive.name}  {archive.stat().st_size / 1e6:.1f} MB")
    return archive


def main():
    p = argparse.ArgumentParser(description="Build the Agentcrowsnest binary releases.")
    p.add_argument("--platform", action="append", choices=sorted(PLATFORMS), help="only this platform (repeatable)")
    p.add_argument("--version", help="the version in the file names (default: the VERSION file)")
    p.add_argument("--out", default=str(REPO / "dist"), help="where the archives go (default: dist/)")
    p.add_argument("--repo", help="owner/name the release's updates come from (default: GitHub Actions' repository, or origin)")
    p.add_argument("--cache", default=str(REPO / "dist" / ".cache"), help="where downloaded Pythons are kept")
    args = p.parse_args()
    version = args.version or (REPO / "VERSION").read_text().strip()
    out, cache = Path(args.out), Path(args.cache)
    out.mkdir(parents=True, exist_ok=True)
    if not re.fullmatch(r"\d+(\.\d+)*", version):
        raise SystemExit(f"build_release: {version!r} isn't a version like 1.2.3")
    print(f"Agentcrowsnest {version}, Python {PBS_PYTHON} ({PBS_RELEASE}), updates from {args.repo or default_repo()}")
    repo = args.repo or default_repo()
    archives = [build(name, version, out, cache, repo) for name in (args.platform or sorted(PLATFORMS))]
    sums = io.StringIO()
    for a in archives:
        sums.write(f"{hashlib.sha256(a.read_bytes()).hexdigest()}  {a.name}\n")
    (out / "SHA256SUMS").write_text(sums.getvalue())
    print(f"  SHA256SUMS")
    return 0


if __name__ == "__main__":
    sys.exit(main())

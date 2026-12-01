#!/bin/sh
# SPDX-FileCopyrightText: 2026 Mert Şenyurt
# SPDX-License-Identifier: Apache-2.0
# Installs (or updates) Agentcrowsnest from its binary release, with its own Python, so nothing else is needed:
#
#   curl -fsSL https://raw.githubusercontent.com/mertsenyurt/agentcrowsnest/main/get.sh | sh
#
# 1. picks the release for this computer (macOS Apple Silicon or Intel, Linux x86_64 or arm64)
# 2. downloads it from GitHub Releases and checks it against the release's SHA256SUMS
# 3. tries the new version, then unpacks it into ~/.local/share/agentcrowsnest/<version>
# 4. runs its install.sh: ~/.local/share/agentcrowsnest/current and ~/.local/bin/agentcrowsnest point to it, and each
#    agent that is installed (Claude Code, Codex CLI, GitHub Copilot CLI) gets the hooks and the rules
# 5. keeps the version that was in use before (to go back to) and removes older ones
# An install from a git clone switches over to the release (the clone is left as it is). The overview's Update
# button runs this script too (the copy in the installed release), for the new version.
#
# Settings (environment):
#   AGENTCROWSNEST_VERSION=1.0.0       that version instead of the newest one
#   AGENTCROWSNEST_REPO=owner/name     another GitHub repository (e.g. a fork)
#   AGENTCROWSNEST_DOWNLOAD=URL        where the archives are (instead of GitHub; also file:// for testing)
set -eu

REPO="${AGENTCROWSNEST_REPO:-mertsenyurt/agentcrowsnest}"
SHARE="$HOME/.local/share/agentcrowsnest"

say() { printf '%s\n' "$*"; }
fail() { printf 'Agentcrowsnest: %s\n' "$*" >&2; exit 1; }

# 1. Which release.
os="$(uname -s)"
arch="$(uname -m)"
case "$os" in
  Darwin) os=macos
    # A shell under Rosetta says x86_64 on an Apple Silicon Mac: take the native build there.
    if [ "$arch" = x86_64 ] && [ "$(sysctl -n hw.optional.arm64 2>/dev/null || echo 0)" = 1 ]; then arch=arm64; fi ;;
  Linux) os=linux ;;
  *) fail "this system ($os) isn't supported: macOS or Linux only." ;;
esac
case "$arch" in
  arm64|aarch64) arch=arm64 ;;
  x86_64|amd64) arch=x86_64 ;;
  *) fail "this processor ($arch) isn't supported: arm64 or x86_64 only." ;;
esac
platform="$os-$arch"
file="agentcrowsnest-$platform.tar.gz"

if [ -n "${AGENTCROWSNEST_DOWNLOAD:-}" ]; then
  base="${AGENTCROWSNEST_DOWNLOAD%/}"
elif [ -n "${AGENTCROWSNEST_VERSION:-}" ]; then
  base="https://github.com/$REPO/releases/download/v${AGENTCROWSNEST_VERSION#v}"
else
  base="https://github.com/$REPO/releases/latest/download"
fi

command -v curl >/dev/null 2>&1 || fail "curl is needed to download the release."
command -v tar >/dev/null 2>&1 || fail "tar is needed to unpack the release."
if command -v shasum >/dev/null 2>&1; then sha() { shasum -a 256 "$1" | cut -d' ' -f1; }
elif command -v sha256sum >/dev/null 2>&1; then sha() { sha256sum "$1" | cut -d' ' -f1; }
else fail "shasum or sha256sum is needed to check the download."
fi

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT INT TERM

# 2. Download and check.
say "Downloading Agentcrowsnest for $platform"
curl -fL --progress-bar -o "$tmp/$file" "$base/$file" || fail "couldn't download $base/$file"
curl -fsSL -o "$tmp/SHA256SUMS" "$base/SHA256SUMS" || fail "couldn't download $base/SHA256SUMS"
want="$(awk -v f="$file" '$2 == f || $2 == "*" f { print $1 }' "$tmp/SHA256SUMS")"
[ -n "$want" ] || fail "SHA256SUMS doesn't list $file."
got="$(sha "$tmp/$file")"
[ "$got" = "$want" ] || fail "the download is damaged or not the published one (SHA-256 $got, expected $want). Nothing was installed."
say "  checked: SHA-256 matches"

# 3. Unpack into ~/.local/share/agentcrowsnest/<version>.
mkdir -p "$tmp/unpacked"
tar -xzf "$tmp/$file" -C "$tmp/unpacked"
top="$(ls "$tmp/unpacked")"
case "$top" in
  agentcrowsnest-*-"$platform") ;;
  *) fail "unexpected contents in $file ($top)." ;;
esac
version="$(cat "$tmp/unpacked/$top/VERSION")"
case "$version" in
  *[!0-9.]*|"") fail "unexpected version in $file ($version)." ;;
esac
# Try it before anything changes: the command must start with its own Python and know its version.
AGENTCROWSNEST_UPDATE_CHECK=off "$tmp/unpacked/$top/app/bin/agentcrowsnest" version 2>&1 | grep -q "Agentcrowsnest $version" \
  || fail "the new version ($version) doesn't start on this computer. Nothing was changed."
mkdir -p "$SHARE"
dest="$SHARE/$version"
previous="$(readlink "$SHARE/current" 2>/dev/null || true)"
if [ "$(readlink "$SHARE/current" 2>/dev/null || true)" = "$dest" ]; then
  # Reinstalling the version in use: swap the folder in one move, so running hooks never see it half there.
  rm -rf "$dest.old"
  mv "$dest" "$dest.old"
  mv "$tmp/unpacked/$top" "$dest"
  rm -rf "$dest.old"
else
  rm -rf "$dest"
  mv "$tmp/unpacked/$top" "$dest"
fi
say "  unpacked Agentcrowsnest $version into $dest"

# 4. Set it up (links, hooks, rules) with its own install.sh and Python. If that fails, go back to the version before.
if ! bash "$dest/install.sh"; then
  if [ -n "$previous" ] && [ "$previous" != "$dest" ] && [ -e "$previous" ]; then
    ln -sfn "$previous" "$SHARE/current"
    fail "setting up $version failed; went back to $(basename "$previous")."
  fi
  fail "setting up $version failed."
fi

# 5. Keep the version used before (in its own folder), remove older ones. A git clone is never touched.
for old in "$SHARE"/[0-9]*; do
  [ -d "$old" ] || continue
  case "$old" in "$dest"|"$previous") continue ;; esac
  case "$(basename "$old")" in *[!0-9.]*) continue ;; esac
  rm -rf "$old" && say "  removed the old version $(basename "$old")"
done

#!/usr/bin/env bash
set -euo pipefail
VERSION='2.4.3'
ROOT=/home/ubuntu/cloudclue
URL="https://github.com/containerd/nerdctl/releases/download/v${VERSION}"
TOOLS="$ROOT/tools"
TMP=$(mktemp -d "$ROOT/.nerdctl-install.XXXXXX")
trap 'rm -rf "$TMP"' EXIT
mkdir -p "$TOOLS"
curl -fsSL --retry 3 "$URL/SHA256SUMS" -o "$TMP/SHA256SUMS"
curl -fsSL --retry 3 "$URL/nerdctl-${VERSION}-linux-amd64.tar.gz" -o "$TMP/nerdctl.tar.gz"
expected=$(awk '$2=="nerdctl-'"$VERSION"'-linux-amd64.tar.gz" {print $1}' "$TMP/SHA256SUMS")
actual=$(sha256sum "$TMP/nerdctl.tar.gz" | awk '{print $1}')
[[ -n "$expected" && "$expected" == "$actual" ]] || { echo 'nerdctl checksum mismatch.' >&2; exit 2; }
mkdir "$TMP/unpack"
tar -xzf "$TMP/nerdctl.tar.gz" -C "$TMP/unpack" nerdctl
install -m 0755 "$TMP/unpack/nerdctl" "$TOOLS/nerdctl"
"$TOOLS/nerdctl" --version
printf 'source archive sha256: %s\n' "$actual" > "$TOOLS/nerdctl.sha256"
sha256sum "$TOOLS/nerdctl" >> "$TOOLS/nerdctl.sha256"
echo 'Binary is stored only under the project directory; no system daemon/package was installed.'

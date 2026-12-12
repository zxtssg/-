#!/usr/bin/env python3
"""Fetch and verify the pinned official BuildKit CLI/daemon into the project tree."""
import hashlib
import json
import os
import pathlib
import tarfile
import urllib.request

ROOT = pathlib.Path("/home/ubuntu/cloudclue")
VERSION = "v0.35.1"
ASSET_NAME = f"buildkit-{VERSION}.linux-amd64.tar.gz"
API_URL = f"https://api.github.com/repos/moby/buildkit/releases/tags/{VERSION}"
ARCHIVE = ROOT / "cache" / ASSET_NAME
DEST = ROOT / "tools" / f"buildkit-{VERSION}"

def download(url: str, path: pathlib.Path) -> None:
    request = urllib.request.Request(url, headers={"User-Agent": "cloudclue-phase1b-vm132"})
    with urllib.request.urlopen(request, timeout=30) as response, path.open("wb") as out:
        while True:
            block = response.read(1024 * 1024)
            if not block:
                break
            out.write(block)

def main() -> None:
    ROOT.joinpath("cache").mkdir(parents=True, exist_ok=True)
    ROOT.joinpath("tools").mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(API_URL, timeout=15) as response:
        release = json.load(response)
    asset = next(item for item in release["assets"] if item["name"] == ASSET_NAME)
    expected = asset.get("digest")
    if not expected or not expected.startswith("sha256:"):
        raise SystemExit("Official GitHub release API did not provide the asset SHA256; refusing unverified install.")
    if not ARCHIVE.exists() or ARCHIVE.stat().st_size != asset["size"]:
        print(f"Downloading {ASSET_NAME} ({asset['size']} bytes)", flush=True)
        download(asset["browser_download_url"], ARCHIVE)
    actual = hashlib.sha256(ARCHIVE.read_bytes()).hexdigest()
    if actual != expected.removeprefix("sha256:") or ARCHIVE.stat().st_size != asset["size"]:
        raise SystemExit(f"BuildKit archive verification failed: sha256={actual}, expected={expected}, size={ARCHIVE.stat().st_size}/{asset['size']}")
    DEST.mkdir(parents=True, exist_ok=True)
    with tarfile.open(ARCHIVE, "r:gz") as archive:
        members = [member for member in archive.getmembers() if member.name in ("bin/buildctl", "bin/buildkitd")]
        if {member.name for member in members} != {"bin/buildctl", "bin/buildkitd"}:
            raise SystemExit("Official BuildKit archive did not contain expected buildctl/buildkitd binaries.")
        for member in members:
            source = archive.extractfile(member)
            assert source is not None
            output = DEST / pathlib.Path(member.name).name
            output.write_bytes(source.read())
            output.chmod(0o755)
    print(f"verified release={VERSION} asset={ASSET_NAME} sha256={actual} size={ARCHIVE.stat().st_size}")
    os.system(f"{DEST}/buildkitd --version")
    os.system(f"{DEST}/buildctl --version")

if __name__ == "__main__":
    main()

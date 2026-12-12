"""Verify checksums and create a timestamped, credential-free delivery tarball."""
import hashlib
import tarfile
from datetime import datetime
from pathlib import Path

root = Path(__file__).resolve().parents[1]
parent = root.parent
for line in (root / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
    digest, relative = line.split("  ", 1)
    path = root / relative
    assert path.is_file(), relative
    assert hashlib.sha256(path.read_bytes()).hexdigest() == digest, relative

stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
archive = parent / f"cloudclue_phase2a_delivery_{stamp}.tar.gz"
with tarfile.open(archive, "w:gz") as stream:
    for path in sorted(root.rglob("*")):
        if not path.is_file() or "__pycache__" in path.parts or path.suffix == ".pyc":
            continue
        relative = path.relative_to(parent)
        stream.add(path, arcname=relative.as_posix(), recursive=False)
with tarfile.open(archive, "r:gz") as stream:
    names = {item.name for item in stream.getmembers()}
    assert f"{root.name}/report.md" in names
    assert f"{root.name}/SHA256SUMS" in names
    assert f"{root.name}/metrics_catalog.md" in names
    assert f"{root.name}/data_quality_report.md" in names
print(f"archive={archive}")
print(f"size_bytes={archive.stat().st_size}")
print(f"sha256={hashlib.sha256(archive.read_bytes()).hexdigest()}")

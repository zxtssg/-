"""Write SHA256SUMS for all delivery files except SHA256SUMS itself."""
import hashlib
from pathlib import Path

root = Path(__file__).resolve().parents[1]
entries = []
for path in sorted(root.rglob("*"), key=lambda p: p.relative_to(root).as_posix()):
    if not path.is_file() or path.name == "SHA256SUMS" or "__pycache__" in path.parts:
        continue
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    entries.append(f"{digest.hexdigest()}  {path.relative_to(root).as_posix()}")
(root / "SHA256SUMS").write_text("\n".join(entries) + "\n", encoding="utf-8")
print(f"checksummed_files={len(entries)}")

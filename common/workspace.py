"""File snapshots: agents receive file contents, not disk paths, so they can run as separate services
(A2A, Container Apps) without shared storage."""
from __future__ import annotations

import hashlib
import json
import tempfile
from pathlib import Path

INCLUDE = ('*.py', 'requirements*.txt', '*.cfg', '*.toml', '*.ini', '*.env', '*.yml', '*.yaml', '*.json')
SKIP_DIRS = {'.git', '.venv', 'venv', '__pycache__', 'node_modules', '.pytest_cache'}
MAX_FILE_BYTES = 200_000
_CACHE: dict[str, Path] = {}


def snapshot(base: Path, only: set[str] | None = None) -> dict[str, str]:
    """Read scannable text files under `base` into {relative/path: content}."""
    out = {}
    for pattern in INCLUDE:
        for p in base.rglob(pattern):
            rel = p.relative_to(base).as_posix()
            if not p.is_file() or SKIP_DIRS & set(p.relative_to(base).parts) or p.stat().st_size > MAX_FILE_BYTES:
                continue
            if only is not None and rel not in only:
                continue
            out[rel] = p.read_text(encoding='utf-8', errors='ignore')
    return dict(sorted(out.items()))


def materialize(files: dict[str, str]) -> Path:
    """Write a snapshot to a temporary folder (cached by content) and return its path."""
    key = hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()[:16]
    if key in _CACHE and _CACHE[key].exists():
        return _CACHE[key]
    root = Path(tempfile.mkdtemp(prefix=f'cg-{key}-'))
    for rel, text in files.items():
        dest = (root / rel).resolve()
        if root.resolve() not in dest.parents:
            raise ValueError(f'unsafe path in snapshot: {rel}')
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(text, encoding='utf-8')
    _CACHE[key] = root
    return root

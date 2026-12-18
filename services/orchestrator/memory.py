"""Long-term memory: accepted false positives / suppressions (Phase 7).

Stand-in for the Cosmos DB 'feedback' container: a JSON file on a Docker volume
(MEMORY_FILE, default /data/memory.json) so it survives restarts.
A suppression matches findings in the same repository with the same rule (title)
and a file path matching file_pattern (glob, e.g. tests/fixtures/*).
"""
import json
import os
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

PATH = Path(os.environ.get('MEMORY_FILE', '/data/memory.json'))
_lock = threading.Lock()


def _load() -> list[dict]:
    try:
        return json.loads(PATH.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return []


def _save(items: list[dict]) -> None:
    PATH.parent.mkdir(parents=True, exist_ok=True)
    PATH.write_text(json.dumps(items, indent=2))


def list_suppressions(repo: str | None = None) -> list[dict]:
    items = _load()
    return [s for s in items if repo is None or s['repo'] == repo]


def add_suppression(repo: str, title: str, file_pattern: str, reason: str, decided_by: str) -> dict:
    item = {'id': uuid.uuid4().hex[:8], 'repo': repo, 'title': title, 'file_pattern': file_pattern,
            'reason': reason, 'decided_by': decided_by,
            'created_at': datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}
    with _lock:
        items = _load(); items.append(item); _save(items)
    return item


def delete_suppression(sid: str) -> bool:
    with _lock:
        items = _load()
        kept = [s for s in items if s['id'] != sid]
        _save(kept)
    return len(kept) != len(items)

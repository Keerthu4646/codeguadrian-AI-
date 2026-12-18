"""Scanner agent skills (A2A: scan_files)."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from common.workspace import materialize        # noqa: E402


def scan_files(files: dict, paths: list, tool_findings: list, token_budget: int = 0) -> dict:
    """LLM review of `paths` (one fan-out group). Returns verified findings (not merged) and stats."""
    from langchain_core.callbacks import get_usage_metadata_callback
    from agent import ScannerAgent
    agent = ScannerAgent()
    agent.token_budget = token_budget
    with get_usage_metadata_callback() as usage:
        findings = agent.scan_files(materialize(files), paths, tool_findings)
    tokens = agent.tokens_used or sum(u.get('total_tokens', 0) for u in usage.usage_metadata.values())
    return {'findings': findings, 'stats': {**agent.stats, 'tokens': tokens}}


SKILLS = {'scan_files': scan_files}

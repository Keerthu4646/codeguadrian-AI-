"""Code Validation Agent skills (A2A: validate_findings)."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from common.workspace import materialize        # noqa: E402


def validate_findings(files: dict, findings: list) -> dict:
    from langchain_core.callbacks import get_usage_metadata_callback
    from validator import ValidationAgent
    agent = ValidationAgent()
    with get_usage_metadata_callback() as usage:
        kept = agent.validate(materialize(files), findings)
    tokens = sum(u.get('total_tokens', 0) for u in usage.usage_metadata.values())
    return {'kept': kept, 'rejected': agent.rejected, 'stats': {**agent.stats, 'tokens': tokens}}


SKILLS = {'validate_findings': validate_findings}

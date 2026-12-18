"""Report Validation Agent skills (A2A: validate_report). Uses the Foundry-hosted agent for the
judgement checks when FOUNDRY_PROJECT_ENDPOINT + FOUNDRY_AGENT_ID are set (Phase 11)."""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from common.workspace import materialize        # noqa: E402


def validate_report(report: dict, files: dict) -> dict:
    from report_validator import validate_report as check
    llm = None
    if os.environ.get('FOUNDRY_PROJECT_ENDPOINT') and os.environ.get('FOUNDRY_AGENT_ID'):
        from foundry_agent import FoundryJudge
        llm = FoundryJudge()
    result = check(report, materialize(files), llm=llm)
    result['judge'] = 'foundry-agent' if llm else ('azure-openai' if os.environ.get('AOAI_ENDPOINT') else 'none')
    return result


SKILLS = {'validate_report': validate_report}

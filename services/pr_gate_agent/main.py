"""PR Gate Agent service (A2A): wraps the deterministic policy. Code decides, not the LLM."""
from common.agent_stub import make_agent_app
from common.models import Finding
from policy import decide


def handle(inp: dict) -> dict:
    findings = [Finding(**f) for f in inp.get('validated_findings', [])]
    return {'decision': decide(findings, inp.get('scan_ok', True), inp.get('report_ok', True))}


app = make_agent_app('pr-gate-agent', 'Approves or blocks pull requests by fixed policy',
                     ['decide_pr', 'publish_result'], handle)

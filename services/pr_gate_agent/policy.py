"""Deterministic PR gate policy (Section 4.4). Code, not the LLM, decides."""
from common.models import Finding, Severity


def decide(findings: list[Finding], scan_ok: bool = True, report_ok: bool = True) -> str:
    if not scan_ok or not report_ok:
        return 'BLOCK'                       # fail closed
    if any(f.severity in (Severity.CRITICAL, Severity.MAJOR) for f in findings):
        return 'BLOCK'
    if findings:
        return 'APPROVE_WITH_WARNINGS'
    return 'APPROVE'

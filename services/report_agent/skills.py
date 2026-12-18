"""Report Generator skills (A2A: build_report)."""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(ROOT / 'rag'))


def build_report(findings: list, meta: dict, rejected: list | None = None, defects: list | None = None,
                 first_build: bool = True) -> dict:
    """First build: plain-language explanations (LLM) and knowledge citations (RAG). Rebuilds apply
    report-validation defects. Returns the report and the (possibly enriched) findings."""
    from langchain_core.callbacks import get_usage_metadata_callback
    from report import build_report as make, enrich_explanations
    tokens = 0
    if first_build:
        if os.environ.get('AOAI_ENDPOINT') and os.environ.get('REPORT_EXPLAIN_LLM', 'on') != 'off':
            with get_usage_metadata_callback() as usage:
                findings, _ = enrich_explanations(findings)
            tokens = sum(u.get('total_tokens', 0) for u in usage.usage_metadata.values())
        try:
            from retrieve import available, cite
            if available():
                findings = cite(findings)
        except Exception:
            pass
    meta = {**meta, 'knowledge_sources': sorted({r for f in findings for r in f.get('references', [])})}
    return {'report': make(findings, meta, rejected or [], defects), 'findings': findings, 'tokens': tokens}


SKILLS = {'build_report': build_report}

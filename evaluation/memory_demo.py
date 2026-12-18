"""Phase 7 checkpoint: scan the same repository twice, then suppress a false positive and fix a defect.

Uses the findings saved by `python evaluation\\evaluate.py --save` (or --llm --save) and the memory store
(MEMORY_DB, default memory.db; Cosmos DB when COSMOS_ENDPOINT is set) under the repo name 'seeded_repo-demo'.
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from common.memory import apply_feedback, fingerprint, get_memory, tag_changes   # noqa: E402

REPO = 'seeded_repo-demo'


def scan(mem, n, findings):
    active, suppressed = apply_feedback(findings, mem.feedback(REPO))
    tagged, fixed = tag_changes(active, mem.open_findings(REPO), suppressed)
    mem.save_findings(REPO, f'demo-{n}', tagged, [f['fingerprint'] for f in fixed])
    new = sum(f['change'] == 'new' for f in tagged)
    print(f'Scan {n}: {len(tagged)} reported ({new} new, {len(tagged) - new} existing), '
          f'{len(fixed)} fixed, {len(suppressed)} suppressed')
    return tagged, fixed, suppressed


def main():
    src = next((HERE / n for n in ('findings_llm.json', 'findings_tools.json') if (HERE / n).exists()), None)
    if not src:
        sys.exit('Run first:  python evaluation\\evaluate.py --save')
    findings = json.loads(src.read_text())
    mem = get_memory()
    mem.reset(REPO)
    print(f'Using {src.name} ({len(findings)} findings)\n')

    scan(mem, 1, findings)
    scan(mem, 2, findings)

    fp_target = next((f for f in findings if f['severity'] in ('minor', 'info')), findings[-1])
    mem.add_feedback(REPO, fingerprint(fp_target), 'false_positive', 'user10', 'reviewed: not a real issue')
    print(f"\nDeveloper marks as false positive: {fp_target['file_path']}:{fp_target['start_line']} "
          f"{fp_target['title'][:50]}")
    _, _, suppressed = scan(mem, 3, findings)
    print(f"  suppressed by {suppressed[0]['suppressed_by']['user']} at {suppressed[0]['suppressed_by']['at']}")

    fixed_target = next(f for f in findings if f is not fp_target)
    print(f"\nCode fixed: {fixed_target['file_path']}:{fixed_target['start_line']} {fixed_target['title'][:50]}")
    _, fixed, _ = scan(mem, 4, [f for f in findings if f is not fixed_target])
    print(f"  reported as fixed: {fixed[0]['file_path']}:{fixed[0]['start_line']}")

    print(f"\nMemory now holds {len(mem.all_findings(REPO))} findings for {REPO}: "
          f"{sum(x['memory_status'] == 'open' for x in mem.all_findings(REPO))} open, "
          f"{sum(x['memory_status'] == 'fixed' for x in mem.all_findings(REPO))} fixed")


if __name__ == '__main__':
    main()

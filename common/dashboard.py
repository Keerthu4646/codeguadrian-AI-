"""Phase 13 dashboard: scans per day, average duration, block rate, validator rejection rate and
tokens per scan, built from the run records in memory (works with SQLite or Cosmos DB)."""
from __future__ import annotations

import html
from collections import defaultdict

PRICE_PER_1K_TOKENS = 0.0  # set your model's blended price to estimate cost


def metrics(runs: list[dict]) -> dict:
    scans = [r for r in runs if r.get('report_status') in ('approved', 'failed')]
    pr = [r for r in scans if r.get('mode') == 'pr']
    by_day = defaultdict(int)
    for r in scans:
        by_day[str(r.get('at', ''))[:10]] += 1
    vin = sum(r.get('validator_input', 0) for r in scans)
    vrej = sum(r.get('validator_rejected', 0) for r in scans)
    tokens = [r.get('tokens', 0) for r in scans]
    return {
        'scans': len(scans), 'scans_per_day': dict(sorted(by_day.items())),
        'avg_duration_seconds': round(sum(r.get('duration_seconds', 0) for r in scans) / len(scans), 1) if scans else 0,
        'block_rate': round(sum(r.get('decision') == 'block' for r in pr) / len(pr), 2) if pr else 0,
        'override_count': sum(r.get('decision') == 'approve_override' for r in pr),
        'validator_rejection_rate': round(vrej / vin, 2) if vin else 0,
        'avg_tokens_per_scan': round(sum(tokens) / len(tokens)) if tokens else 0,
        'failed_report_validations': sum(r.get('report_status') == 'failed' for r in scans),
    }


def render(repo_runs: dict[str, list[dict]]) -> str:
    all_runs = [r for runs in repo_runs.values() for r in runs]
    m = metrics(all_runs)
    tiles = [('Scans', m['scans']), ('Avg duration', f"{m['avg_duration_seconds']} s"),
             ('PR block rate', f"{m['block_rate']:.0%}"), ('Validator rejection rate', f"{m['validator_rejection_rate']:.0%}"),
             ('Avg tokens / scan', m['avg_tokens_per_scan']), ('Report validation failures', m['failed_report_validations'])]
    tile_html = ''.join(f'<div class="t"><div class="v">{html.escape(str(v))}</div><div class="l">{html.escape(k)}</div></div>'
                        for k, v in tiles)
    peak = max(m['scans_per_day'].values() or [1])
    bars = ''.join(f'<div class="row"><span>{d}</span><div class="bar" style="width:{int(240 * n / peak)}px"></div>'
                   f'<b>{n}</b></div>' for d, n in m['scans_per_day'].items())
    rows = ''.join(f"<tr><td>{html.escape(str(r.get('at', ''))[:19])}</td><td>{html.escape(repo)}</td>"
                   f"<td>{html.escape(str(r.get('mode')))}</td><td>{html.escape(str(r.get('decision')))}</td>"
                   f"<td>{r.get('findings', '')}</td><td>{r.get('duration_seconds', '')}</td><td>{r.get('tokens', '')}</td></tr>"
                   for repo, runs in repo_runs.items() for r in runs[-30:])
    return f'''<!DOCTYPE html><html><head><meta charset="utf-8"><title>CodeGuardian AI dashboard</title><style>
body{{font-family:Segoe UI,Arial,sans-serif;max-width:1000px;margin:24px auto;color:#101828}}
.tiles{{display:grid;grid-template-columns:repeat(3,1fr);gap:12px}} .t{{border:1px solid #eaecf0;border-radius:8px;padding:14px}}
.v{{font-size:26px;font-weight:600}} .l{{color:#667085;font-size:13px}}
.row{{display:flex;gap:8px;align-items:center;margin:4px 0}} .row span{{width:100px;color:#667085}}
.bar{{height:14px;background:#1570ef;border-radius:3px}}
table{{border-collapse:collapse;width:100%;font-size:13px}} td,th{{border-bottom:1px solid #eaecf0;padding:6px;text-align:left}}
</style></head><body><h1>CodeGuardian AI – operations dashboard</h1><div class="tiles">{tile_html}</div>
<h2>Scans per day</h2>{bars or '<p>No scans yet.</p>'}
<h2>Recent runs</h2><table><tr><th>Time (UTC)</th><th>Repository</th><th>Mode</th><th>Decision</th><th>Findings</th>
<th>Seconds</th><th>Tokens</th></tr>{rows}</table></body></html>'''

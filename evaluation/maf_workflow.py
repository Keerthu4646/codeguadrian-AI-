"""Phase 11B: CodeGuardian as Microsoft Agent Framework workflows, compared with the LangGraph graph.

  sequential:  prepare -> tools -> scanner agent -> code validation -> PR gate (MAF agent when AI is on)
  concurrent:  prepare -> [security scan | quality scan] (fan-out) -> combine (fan-in) -> validation -> PR gate
Both reuse the same agent skills as LangGraph. Results are written to evaluation/maf_results.json.
Usage:  python evaluation\\maf_workflow.py
"""
import asyncio
import json
import os
import sys
import time
from pathlib import Path

from typing_extensions import Never

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'services' / 'orchestrator'))

SECURITY_TOOLS = ['run_bandit', 'run_dependency_audit', 'run_secret_scan']
QUALITY_TOOLS = ['run_linter']


def tools_available() -> list[str]:
    import shutil
    wanted = [t for t in os.environ.get('ANALYSIS_TOOLS', '').split(',') if t]
    if wanted:
        return wanted
    return [t for t in SECURITY_TOOLS + QUALITY_TOOLS if t != 'run_secret_scan' or shutil.which('gitleaks')]


def build_workflows():
    from agent_framework import WorkflowBuilder, WorkflowContext, executor
    import graph as g
    from common.workspace import snapshot
    ai = bool(os.environ.get('AOAI_ENDPOINT'))
    allowed = tools_available()

    def analyse(files, tools):
        tools = [t for t in tools if t in allowed]
        return g.run_tool('analysis', 'analyze_files', {'files': files, 'tools': tools}, 'maf') if tools \
            else {'findings': [], 'errors': []}

    @executor(id='prepare')
    async def prepare(repo: str, ctx: WorkflowContext[dict]) -> None:
        await ctx.send_message({'repo': repo, 'files': snapshot(HERE / repo)})

    @executor(id='tools')
    async def tools(s: dict, ctx: WorkflowContext[dict]) -> None:
        r = await asyncio.to_thread(analyse, s['files'], SECURITY_TOOLS + QUALITY_TOOLS)
        await ctx.send_message({**s, 'findings': r['findings'], 'errors': r['errors']})

    @executor(id='security_scan')
    async def security(s: dict, ctx: WorkflowContext[dict]) -> None:
        r = await asyncio.to_thread(analyse, s['files'], SECURITY_TOOLS)
        await ctx.send_message({**s, 'findings': r['findings'], 'errors': r['errors'], 'part': 'security'})

    @executor(id='quality_scan')
    async def quality(s: dict, ctx: WorkflowContext[dict]) -> None:
        r = await asyncio.to_thread(analyse, s['files'], QUALITY_TOOLS)
        await ctx.send_message({**s, 'findings': r['findings'], 'errors': r['errors'], 'part': 'quality'})

    @executor(id='combine')
    async def combine(parts: list[dict], ctx: WorkflowContext[dict]) -> None:
        dedupe = g._load_mcp_module('analysis_mcp', 'server').deduplicate     # same rule as run_all_tools
        await ctx.send_message({**parts[0], 'findings': dedupe([f for p in parts for f in p['findings']]),
                                'errors': [e for p in parts for e in p['errors']]})

    @executor(id='scanner')
    async def scanner(s: dict, ctx: WorkflowContext[dict]) -> None:
        if ai:
            out = await asyncio.to_thread(g.run_skill, 'scanner', 'scan_files',
                                          {'files': s['files'], 'paths': sorted(p for p in s['files'] if p.endswith('.py')),
                                           'tool_findings': s['findings'], 'token_budget': 0}, 'maf')
            sys.path.insert(0, str(ROOT / 'services' / 'scanner_agent'))
            from agent import merge
            s = {**s, 'findings': merge(s['findings'], out['findings'])}
        await ctx.send_message(s)

    @executor(id='validation')
    async def validation(s: dict, ctx: WorkflowContext[dict]) -> None:
        if ai:
            out = await asyncio.to_thread(g.run_skill, 'validator', 'validate_findings',
                                          {'files': s['files'], 'findings': s['findings']}, 'maf')
            s = {**s, 'findings': out['kept'], 'rejected': len(out['rejected'])}
        await ctx.send_message(s)

    @executor(id='pr_gate')
    async def pr_gate(s: dict, ctx: WorkflowContext[Never, dict]) -> None:
        if ai:
            sys.path.insert(0, str(ROOT / 'services' / 'pr_gate_agent'))
            from maf_agent import run_pr_gate
            result = await run_pr_gate(s['findings'])
        else:
            from importlib import import_module
            sys.path.insert(0, str(ROOT / 'services' / 'pr_gate_agent'))
            result = import_module('skills').decide_pr(s['findings'], s['errors'])
        await ctx.yield_output({'decision': result['decision'], 'reason': result['reason'],
                                'findings': len(s['findings']), 'errors': s['errors'],
                                'agent_summary': result.get('agent_summary'), 'agent_agrees': result.get('agent_agrees')})

    sequential = (WorkflowBuilder(start_executor=prepare, name='codeguardian-sequential')
                  .add_chain([prepare, tools, scanner, validation, pr_gate]).build())
    concurrent = (WorkflowBuilder(start_executor=prepare, name='codeguardian-concurrent')
                  .add_fan_out_edges(prepare, [security, quality]).add_fan_in_edges([security, quality], combine)
                  .add_chain([combine, scanner, validation, pr_gate]).build())
    return sequential, concurrent


def langgraph_run():
    from common.orchestrator import load
    orch = load()
    t0 = time.monotonic()
    os.environ['HUMAN_REVIEW'] = 'off'
    r = orch.run_scan({'repo': 'seeded_repo', 'mode': 'pr'})
    return {'decision': r['decision'], 'findings': r['findings'], 'seconds': round(time.monotonic() - t0, 1)}


def loc(path: Path) -> int:
    return sum(1 for l in path.read_text().splitlines() if l.strip() and not l.strip().startswith('#'))


async def main():
    os.environ.setdefault('WORK_DIR', str(HERE))
    sequential, concurrent = build_workflows()
    out = {'ai': bool(os.environ.get('AOAI_ENDPOINT'))}
    for name, wf in (('maf_sequential', sequential), ('maf_concurrent', concurrent)):
        t0 = time.monotonic()
        result = (await wf.run('seeded_repo')).get_outputs()[0]
        out[name] = {**result, 'seconds': round(time.monotonic() - t0, 1)}
        print(f"{name:<16} decision={result['decision']:<22} findings={result['findings']:<4} "
              f"seconds={out[name]['seconds']}" + (f" agent_agrees={result['agent_agrees']}" if out['ai'] else ''))
    out['langgraph'] = langgraph_run()
    print(f"{'langgraph':<16} decision={out['langgraph']['decision']:<22} findings={out['langgraph']['findings']:<4} "
          f"seconds={out['langgraph']['seconds']}")
    out['lines_of_code'] = {'maf_workflows (evaluation/maf_workflow.py)': loc(Path(__file__)),
                            'maf_pr_gate_agent (services/pr_gate_agent/maf_agent.py)': loc(ROOT / 'services/pr_gate_agent/maf_agent.py'),
                            'langgraph_graph (services/orchestrator/graph.py)': loc(ROOT / 'services/orchestrator/graph.py')}
    same = len({out['maf_sequential']['decision'], out['maf_concurrent']['decision'], out['langgraph']['decision']}) == 1
    out['decisions_agree'] = same
    print(f"All three agree on the decision: {same}")
    (HERE / 'maf_results.json').write_text(json.dumps(out, indent=2, default=str))
    return same


if __name__ == '__main__':
    sys.exit(0 if asyncio.run(main()) else 1)

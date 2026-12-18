"""Phase 4 RAG with the offline test embedder (no Azure needed)."""
import os
import sys
from pathlib import Path

os.environ['RAG_EMBEDDER'] = 'hash'
os.environ['RAG_BACKEND'] = 'local'
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'rag'))

import ingest                                   # noqa: E402
import retrieve as R                            # noqa: E402
from knowledge import embed, load_chunks        # noqa: E402


_SAVED = {}


def setup_module(_):
    # Use a temporary index so the tests never overwrite your real rag/index_local.json
    import tempfile
    tmp = Path(tempfile.mkdtemp()) / 'index_local.json'
    _SAVED['paths'] = (ingest.LOCAL_INDEX, R.LOCAL_INDEX)
    ingest.LOCAL_INDEX = R.LOCAL_INDEX = tmp
    chunks = load_chunks()
    ingest.build_local(chunks, embed([c['content'] for c in chunks]))
    R._local_chunks.cache_clear()
    R._by_cwe.cache_clear()


def teardown_module(_):
    ingest.LOCAL_INDEX, R.LOCAL_INDEX = _SAVED['paths']
    R._local_chunks.cache_clear()
    R._by_cwe.cache_clear()


def test_chunks_carry_metadata():
    chunks = {c['source']: c for c in load_chunks()}
    c = chunks['cwe/CWE-89.md']
    assert c['cwe_id'] == 'CWE-89' and c['owasp_id'] == 'A03:2021' and c['url'].startswith('https://')
    assert chunks['org_standards/sample-org-standards.md']['mandatory'] is True


def test_retrieval_checkpoint_passes():
    sys.path.insert(0, str(ROOT / 'rag'))
    import eval_retrieval
    assert eval_retrieval.main(3) >= 9


def test_cite_adds_sources_and_owasp_but_never_invents():
    findings = [{'id': 'A', 'cwe': 'CWE-89'}, {'id': 'B', 'cwe': 'CWE-259'}, {'id': 'C', 'cwe': 'CWE-9999'},
                {'id': 'D'}]
    a, b, c, d = R.cite(findings)
    assert a['owasp'] == 'A03:2021' and any('cwe.mitre.org' in r for r in a['references'])
    assert b['references'] and b['owasp'] == 'A07:2021'          # CWE-259 -> CWE-798 alias
    assert 'references' not in c and 'references' not in d


def test_langchain_tool_returns_sources():
    out = R.knowledge_tool().invoke({'query': 'pickle untrusted data'})
    assert '[cwe/CWE-502.md]' in out or 'pickle' in out.lower()


def test_references_are_links_or_knowledge_files():
    (f,) = R.cite([{'id': 'A', 'cwe': 'CWE-89'}])
    for r in f['references']:
        assert r.startswith('https://') or (ROOT / 'rag' / 'data' / r).is_file()

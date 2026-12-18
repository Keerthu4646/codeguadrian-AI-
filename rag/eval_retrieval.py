"""Phase 4 checkpoint: 10 test questions; the expected document must be in the top k (target 9/10)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from retrieve import retrieve      # noqa: E402

TESTS = [
    ('How should SQL queries be built safely in Python?', 'cwe/CWE-89.md'),
    ('Is subprocess with shell=True dangerous when the command includes user input?', 'cwe/CWE-78.md'),
    ('Where should API keys and passwords be stored instead of source code?', 'cwe/CWE-798.md'),
    ('Is it safe to unpickle data received from a client?', 'cwe/CWE-502.md'),
    ('Which algorithm should be used to hash user passwords?', 'cwe/CWE-328.md'),
    ('dict.get returns None and then the code indexes the result', 'cwe/CWE-476.md'),
    ('loop uses range(len(items) + 1) and raises IndexError', 'cwe/CWE-193.md'),
    ('file opened without with statement is never closed', 'cwe/CWE-772.md'),
    ('requirements.txt pins an old library version with known CVEs', 'cwe/CWE-1395.md'),
    ('function has a mutable list as default argument', 'python_secure_coding/python-code-quality.md'),
]


def main(k: int = 3):
    hits = 0
    for q, expected in TESTS:
        got = [p['source'] for p in retrieve(q, k=k)]
        ok = expected in got
        hits += ok
        print(f"{'PASS' if ok else 'FAIL'}  {q[:62]:<62}  top: {got[0] if got else '-'}")
    print(f'\nRetrieval: {hits}/{len(TESTS)} expected sources in top {k} (target 9/10)')
    return hits


if __name__ == '__main__':
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 3)

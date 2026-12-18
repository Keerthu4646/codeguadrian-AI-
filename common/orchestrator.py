"""Load the orchestrator API module by path (several services have a main.py; never rely on sys.path order)."""
import importlib.util
import sys
from pathlib import Path

NAME = 'cg_orchestrator_main'


def load():
    if NAME not in sys.modules:
        path = Path(__file__).resolve().parents[1] / 'services' / 'orchestrator' / 'main.py'
        sys.path.insert(0, str(path.parent))
        spec = importlib.util.spec_from_file_location(NAME, path)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[NAME] = mod
        spec.loader.exec_module(mod)
    return sys.modules[NAME]

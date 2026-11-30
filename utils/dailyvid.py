import importlib.util
import sys
from pathlib import Path
from types import ModuleType


DAILYVID_ROOT = Path(__file__).resolve().parents[2]


def load_dailyvid_module(module_name: str, relative_path: str) -> ModuleType:
    qualified_name = f"_dailypic_shared_{module_name}"
    existing = sys.modules.get(qualified_name)
    if existing is not None:
        return existing

    source_path = DAILYVID_ROOT / relative_path
    spec = importlib.util.spec_from_file_location(qualified_name, source_path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Could not load DailyVid module: {source_path}")

    module = importlib.util.module_from_spec(spec)
    sys.modules[qualified_name] = module
    try:
        spec.loader.exec_module(module)
    except Exception:
        sys.modules.pop(qualified_name, None)
        raise
    return module

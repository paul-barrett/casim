"""Shared helpers for the property tools (check_properties.py and later report tools).

Python 3 stdlib only. Nothing is checked here. The runner, the error type and the
table reader are re-used from check_kgo.py and compare_outputs.py, not copied.
"""
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
sys.dont_write_bytecode = True  # keep the repository free of __pycache__
sys.path.insert(0, str(TOOLS))
from check_kgo import REPO, SetupError, read_record, run_driver  # noqa: E402,F401
from compare_outputs import read_table  # noqa: E402,F401


def resolve_out(out):
    """Return OUT resolved; refuse a directory inside the repository (as check_kgo.py does)."""
    out = Path(out).resolve()
    if out == REPO or REPO in out.parents:
        raise SetupError(f"--out {out} is inside the repository {REPO}")
    return out


def data_files(run_dir):
    """Sorted names of the data files of a run directory: every file except run_info.txt."""
    return sorted(p.name for p in Path(run_dir).iterdir() if p.name != "run_info.txt")

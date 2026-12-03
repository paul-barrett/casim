"""Shared helpers for the property tools (check_properties.py and later report tools).

Python 3 stdlib only. Nothing is checked here. The runner, the error type and the
table reader are re-used from check_kgo.py and compare_outputs.py, not copied.
"""
import re
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
sys.dont_write_bytecode = True  # keep the repository free of __pycache__
sys.path.insert(0, str(TOOLS))
from check_kgo import CLASSES, REPO, RUNTIME_KEYS, SetupError, read_record, run_driver, runtime_record  # noqa: E402,F401
from compare_outputs import compare_file, fmt_first, read_table  # noqa: E402,F401


def resolve_out(out):
    """Return OUT resolved; refuse a directory inside the repository (as check_kgo.py does)."""
    out = Path(out).resolve()
    if out == REPO or REPO in out.parents:
        raise SetupError(f"--out {out} is inside the repository {REPO}")
    return out


def data_files(run_dir):
    """Sorted names of the data files of a run directory: every file except run_info.txt."""
    return sorted(p.name for p in Path(run_dir).iterdir() if p.name != "run_info.txt")


def _group_span(lines, group):
    """Indices of the '&group' line and of its closing '/' line."""
    head = re.compile(rf"\s*&{group}\s*$", re.IGNORECASE)
    for i, line in enumerate(lines):
        if head.match(line):
            for j in range(i + 1, len(lines)):
                if lines[j].strip() == "/":
                    return i, j
            raise SetupError(f"namelist group &{group} has no closing '/'")
    raise SetupError(f"no &{group} group in the input")


def _key_lines(lines, span, key):
    pat = re.compile(rf"\s*{re.escape(key)}\s*=", re.IGNORECASE)
    hits = [k for k in range(span[0] + 1, span[1]) if pat.match(lines[k])]
    if len(hits) > 1:
        raise SetupError(f"'{key}' is set {len(hits)} times in one namelist group")
    return hits


def get_key(text, group, key):
    """Value text of 'key = value' in the namelist group (comment and trailing comma removed), or None."""
    lines = text.splitlines(keepends=True)
    hits = _key_lines(lines, _group_span(lines, group), key)
    return lines[hits[0]].split("=", 1)[1].split("!")[0].strip().rstrip(",").strip() if hits else None


def write_variant(text, run=None, overrides=None):
    """Return the input TEXT with the given keys set in the &run and &overrides groups.

    RUN and OVERRIDES map key to value (a str is written as is, a bool as .true./.false.).
    An existing one-per-line 'key = value' is replaced by '  key = value'; otherwise
    '  key = value' is inserted as the first line after the group header. A group that is
    needed but missing, or a key line holding more than one assignment, is a SetupError.
    """
    lines = text.splitlines(keepends=True)
    for group, items in (("run", run), ("overrides", overrides)):
        for key, value in (items or {}).items():
            text_value = ('.true.' if value else '.false.') if isinstance(value, bool) else value
            new = f"  {key} = {text_value}\n"
            span = _group_span(lines, group)  # recomputed: an insertion shifts the lines
            hits = _key_lines(lines, span, key)
            if not hits:
                lines.insert(span[0] + 1, new)
            elif lines[hits[0]].count("=") > 1:
                raise SetupError(f"'{key}' shares a line with another assignment in &{group}")
            else:
                lines[hits[0]] = new
    return "".join(lines)

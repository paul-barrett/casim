#!/usr/bin/env python3
"""Check two exact properties of a built casim_column_driver (Python 3 stdlib only).

Usage: check_properties.py --exe EXE --out OUTDIR [--case NAME ...] [--cases-dir DIR]

For each case EXE is run twice on <cases-dir>/<case>.in, into OUTDIR/<case>_a and
OUTDIR/<case>_b, and two properties are checked. No tolerance is involved.
  repeatability   both runs hold the same files (except run_info.txt), byte for byte
  non-negativity  in run _a, every value of qv.txt and q1_ql.txt .. q13_m3g.txt, at every
                  output time (t=0 included), is finite and >= 0 (-0.0 counts as >= 0).
                  theta and the diagnostics are not checked.
EXE needs EXE.build_info.txt beside it (written by offline/build_driver.sh).
OUTDIR must be outside the repository and must not already hold output for the cases.

Exit codes: 0 PASS, 1 a check failed (RESULT: FAIL), 2 setup or usage error.
"""
import argparse
import math
import os
import sys
from pathlib import Path

sys.dont_write_bytecode = True  # before the first import: keep the repository free of __pycache__
import property_common as pc  # noqa: E402
from property_common import SetupError  # noqa: E402

CASES = ("ref_idealised", "warm_cloud")
PROGNOSTIC = ("qv",) + tuple(f"q{i}_{s}" for i, s in enumerate(
    ("ql", "qr", "nl", "nr", "m3r", "qi", "qs", "qg", "ni", "ns", "ng", "m3s", "m3g"), start=1))
PROGNOSTIC_FILES = tuple(f"{n}.txt" for n in PROGNOSTIC)
LIST_MAX = 10


def check_repeatability(dir_a, dir_b):
    """Return (ok, number of files, message lines)."""
    names_a, names_b = pc.data_files(dir_a), pc.data_files(dir_b)
    problems = [f"{n}: missing in {dir_b.name}" for n in sorted(set(names_a) - set(names_b))]
    problems += [f"{n}: missing in {dir_a.name}" for n in sorted(set(names_b) - set(names_a))]
    problems += [f"{n}: differs" for n in names_a
                 if n in names_b and (dir_a / n).read_bytes() != (dir_b / n).read_bytes()]
    lines = problems[:LIST_MAX]
    if len(problems) > LIST_MAX:
        lines.append(f"... and {len(problems) - LIST_MAX} more")
    return not problems, len(names_a), lines


def check_non_negative(run_dir):
    """Return (ok, files checked, rows, values checked, message lines) for the prognostic files."""
    missing = [n for n in PROGNOSTIC_FILES if not (run_dir / n).is_file()]
    if missing:
        raise SetupError(f"{run_dir}: no {', '.join(missing)}")
    times = [r[0] for r in pc.read_table(run_dir / "time.txt")]
    lines, total_bad, nvalues = [], 0, 0
    for name in PROGNOSTIC_FILES:
        table = pc.read_table(run_dir / name)
        if table is None or len(table) != len(times):
            raise SetupError(f"{run_dir / name}: not a numeric table with one row per time in time.txt")
        bad = [(times[i], j + 1, v) for i, row in enumerate(table) for j, v in enumerate(row)
               if not (math.isfinite(v) and v >= 0.0)]
        nvalues += sum(len(r) for r in table)
        total_bad += len(bad)
        for t, level, v in bad[:LIST_MAX]:
            lines.append(f"{name}: t={t:g}, level {level}, value {v!r}")
        if len(bad) > LIST_MAX:
            lines.append(f"{name}: ... and {len(bad) - LIST_MAX} more")
    if total_bad:
        lines.append(f"{total_bad} value(s) negative or non-finite in {len(PROGNOSTIC_FILES)} files")
    return not total_bad, len(PROGNOSTIC_FILES), len(times), nvalues, lines


def check_case(case, exe, case_file, out):
    dir_a, dir_b = out / f"{case}_a", out / f"{case}_b"
    pc.run_driver(exe, case_file, dir_a)
    pc.run_driver(exe, case_file, dir_b)
    ok_a, nfiles, lines_a = check_repeatability(dir_a, dir_b)
    ok_b, nprog, nrows, nvalues, lines_b = check_non_negative(dir_a)
    print(f"  repeatability   {'PASS' if ok_a else 'FAIL'}  {nfiles} files, "
          + ("byte-identical in both runs" if ok_a else "runs differ"))
    print("\n".join("    " + ln for ln in lines_a), end="\n" if lines_a else "")
    print(f"  non-negativity  {'PASS' if ok_b else 'FAIL'}  {nprog} files, {nrows} times, {nvalues} values "
          + ("all finite and >= 0" if ok_b else "checked"))
    print("\n".join("    " + ln for ln in lines_b), end="\n" if lines_b else "")
    return ok_a and ok_b


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--exe", type=Path, required=True, help="built casim_column_driver (EXE.build_info.txt beside it)")
    p.add_argument("--out", type=Path, required=True, help="scratch directory outside the repository")
    p.add_argument("--case", action="append", metavar="NAME", help=f"case to check (default: {' '.join(CASES)})")
    p.add_argument("--cases-dir", type=Path, default=pc.REPO / "offline" / "cases")
    try:
        args = p.parse_args(argv)
    except SystemExit as e:
        return 2 if e.code else 0
    try:
        out = pc.resolve_out(args.out)
        cases = args.case or list(CASES)
        for c in cases:
            if not (args.cases_dir / f"{c}.in").is_file():
                raise SetupError(f"unknown case '{c}': no {args.cases_dir / (c + '.in')}")
        if not (args.exe.is_file() and os.access(args.exe, os.X_OK)):
            raise SetupError(f"--exe {args.exe} is not an executable file")
        exe = Path(os.path.abspath(args.exe))  # the driver finds its build record through argv[0]
        info = Path(str(exe) + ".build_info.txt")
        if not info.is_file():
            raise SetupError(f"no build record {info}; build with offline/build_driver.sh")
        rec = pc.read_record(info, ("driver_compiler", "driver_flags"))
        existing = [out / f"{c}_{s}" for c in cases for s in "ab" if (out / f"{c}_{s}").exists()]
        if existing:
            raise SetupError(f"{existing[0]} already exists; use a new --out directory")
        print(f"executable: {exe}\ncompiler:   {rec['driver_compiler']}\nflags:      {rec['driver_flags']}")
        print("note:       -0.0 counts as >= 0")
        out.mkdir(parents=True, exist_ok=True)
        ok = True
        for c in cases:
            print(f"\ncase {c}")
            ok &= check_case(c, exe, args.cases_dir / f"{c}.in", out)
    except SetupError as e:
        sys.stdout.flush()
        print(f"ERROR: {e}", file=sys.stderr)
        return 2
    except OSError as e:
        sys.stdout.flush()
        print(f"ERROR: {type(e).__name__}: {e}", file=sys.stderr)
        return 2
    print("\nRESULT: " + ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

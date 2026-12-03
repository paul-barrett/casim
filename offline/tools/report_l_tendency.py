#!/usr/bin/env python3
"""Report how much the driver output changes when only l_tendency is flipped (Python 3 stdlib only).

Usage: report_l_tendency.py --exe EXE --out OUTDIR [--case NAME ...] [--cases-dir DIR]

REPORT ONLY: no tolerance is applied and nothing passes or fails. Per case EXE is run three
times into OUTDIR/<case>_committed (the input as written), OUTDIR/<case>_same (variant with the
committed l_tendency value: a control) and OUTDIR/<case>_flipped (the opposite value). The
variant inputs are written to OUTDIR/<case>_same.in and <case>_flipped.in. The effective
l_tendency line of every run_info.txt must be the intended one.
  control     same equals committed in every file except input.in and run_info.txt, bitwise
  comparison  flipped against committed (candidate = flipped), per file with
              compare_outputs.compare_file at rtol=atol=0, grouped by the classes of check_kgo.py;
              input.in and run_info.txt are excluded
The prognostics are also compared at the last output time alone.
EXE needs EXE.build_info.txt beside it (written by offline/build_driver.sh).
OUTDIR must be outside the repository and must not already hold output for the cases.

Exit codes: 0 the report was produced (a FAILED control is shown in the text), 2 setup or usage error.
"""
import argparse
import os
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True  # before the first import: keep the repository free of __pycache__
import property_common as pc  # noqa: E402
from property_common import SetupError  # noqa: E402

CASES = ("ref_idealised", "warm_cloud")
EXCLUDED = ("input.in", "run_info.txt")
PROGNOSTIC = re.compile(r"^(qv|theta|q\d+_\w+)\.txt$")
TOP = 10


def ltoa(value):
    return ".true." if value else ".false."


def class_of(name):
    for cls, regex, _rtol, _atol in pc.CLASSES:
        if regex is None or re.search(regex, name):  # the table ends with the catch-all class
            return cls


def run_case(exe, case, case_file, out):
    """Run the three variants; return (committed value, {kind: run directory})."""
    text = case_file.read_text()
    value = pc.get_key(text, "run", "l_tendency")
    if value not in (".true.", ".false."):
        raise SetupError(f"{case_file}: l_tendency in &run is {value!r}, not .true. or .false.")
    committed = value == ".true."
    dirs = {}
    for kind, want in (("committed", committed), ("same", committed), ("flipped", not committed)):
        inp = case_file
        if kind != "committed":
            inp = out / f"{case}_{kind}.in"
            inp.write_text(pc.write_variant(text, run={"l_tendency": want}))
        dirs[kind] = out / f"{case}_{kind}"
        pc.run_driver(exe, inp, dirs[kind])
        got = pc.read_record(dirs[kind] / "run_info.txt", ("l_tendency",))["l_tendency"]
        if got != ltoa(want):
            raise SetupError(f"{dirs[kind] / 'run_info.txt'}: l_tendency is {got}, intended {ltoa(want)}")
    return committed, dirs


def control(da, db):
    """Names that differ (or are missing) between two runs, ignoring input.in and run_info.txt."""
    na = {n for n in pc.data_files(da) if n not in EXCLUDED}
    nb = {n for n in pc.data_files(db) if n not in EXCLUDED}
    bad = [f"{n}: only in one run" for n in sorted(na ^ nb)]
    bad += [f"{n}: bytes differ" for n in sorted(na & nb) if (da / n).read_bytes() != (db / n).read_bytes()]
    return len(na), bad


def compare(flipped, committed):
    """Per-file results of flipped (candidate) against committed (reference), no tolerance."""
    times = [r[0] for r in pc.read_table(committed / "time.txt")]
    results = []
    for name in pc.data_files(committed):
        if name in EXCLUDED:
            continue
        if not (flipped / name).is_file():
            raise SetupError(f"{flipped / name} is missing")
        try:
            r = pc.compare_file(name, flipped, committed, 0.0, 0.0, times)
        except ValueError as e:
            raise SetupError(str(e))
        r["class"] = class_of(name)
        results.append(r)
    return results


def last_row(flipped, committed, name):
    """(max|a-b| over the last row, that divided by max|b| over the row) for a prognostic file."""
    a, b = pc.read_table(flipped / name)[-1], pc.read_table(committed / name)[-1]
    d = max(abs(x - y) for x, y in zip(a, b))
    m = max(abs(y) for y in b)
    return d, (d / m if m > 0 else (0.0 if d == 0 else float("inf")))


def print_case(case, committed, dirs):
    flipped = dirs["flipped"]
    print(f"\ncase {case}: committed l_tendency = {ltoa(committed)}, flipped = {ltoa(not committed)}")
    nfiles, bad = control(dirs["same"], dirs["committed"])
    print(f"  control (same vs committed, {nfiles} files, all but input.in and run_info.txt): "
          + ("bitwise identical" if not bad else f"FAILED, {len(bad)} difference(s)"))
    for line in bad[:TOP]:
        print(f"    {line}")
    results = compare(flipped, dirs["committed"])
    print(f"\n  flipped vs committed: {len(results)} files, no tolerance")
    print(f"  {'class':<13}{'files':>6}{'identical':>10}{'differing':>10}  {'max|a-b|':>10} {'(file)':<14}"
          f"{'norm':>10} {'(file)':<14}")
    for cls, *_ in pc.CLASSES:
        rs = [r for r in results if r["class"] == cls]
        if not rs:
            continue
        diff = [r for r in rs if not r["identical"]]
        wa = max(rs, key=lambda r: r["maxabs"])
        wn = max(rs, key=lambda r: (r["norm"], r["maxabs"]))
        fa, fn = (wa["name"], wn["name"]) if diff else ("-", "-")
        print(f"  {cls:<13}{len(rs):>6}{len(rs) - len(diff):>10}{len(diff):>10}  {wa['maxabs']:>10.3e} {fa:<14}"
              f"{wn['norm']:>10.3e} {fn:<14}")
        if diff:
            nonnum = [r["name"] for r in diff if not r["numeric"]]
            print(f"      first differing value of {wn['name']}: {pc.fmt_first(wn['first'])}"
                  + (f"; non-numeric files differ: {', '.join(nonnum)}" if nonnum else ""))
    nonfinite = sum(r["nonfinite_a"] + r["nonfinite_b"] for r in results)
    if nonfinite:
        print(f"  WARNING: {nonfinite} non-finite value(s) (NaN/Inf) in the compared files")
    top = sorted((r for r in results if not r["identical"]), key=lambda r: (r["norm"], r["maxabs"]), reverse=True)
    print(f"\n  largest normalised differences (norm = max|a-b| / max|b| over the file), up to {TOP}:")
    for r in top[:TOP]:
        print(f"    {r['norm']:.3e}  {r['name']:<14}{r['class']:<13}max|a-b| {r['maxabs']:.3e}  "
              f"first: {pc.fmt_first(r['first'])}")
    if not top:
        print("    none: all files bitwise identical")
    times = [r[0] for r in pc.read_table(dirs["committed"] / "time.txt")]
    print(f"\n  prognostics at the last output time alone (t={times[-1]:g}): max|a-b| / max|b| over that row, "
          "against the all-times norm")
    print(f"    {'file':<14}{'class':<13}{'last-time max|a-b|':>19}{'last-time norm':>16}{'all-times norm':>16}")
    for r in results:
        if PROGNOSTIC.match(r["name"]):
            d, n = last_row(flipped, dirs["committed"], r["name"])
            print(f"    {r['name']:<14}{r['class']:<13}{d:>19.3e}{n:>16.3e}{r['norm']:>16.3e}")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--exe", type=Path, required=True, help="built casim_column_driver (EXE.build_info.txt beside it)")
    p.add_argument("--out", type=Path, required=True, help="scratch directory outside the repository")
    p.add_argument("--case", action="append", metavar="NAME", help=f"case to run (default: {' '.join(CASES)})")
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
        rt = pc.runtime_record(info)
        existing = [q for c in cases for k in ("committed", "same", "flipped")
                    for q in (out / f"{c}_{k}", out / f"{c}_{k}.in") if q.exists()]
        if existing:
            raise SetupError(f"{existing[0]} already exists; use a new --out directory")
        print("l_tendency true versus false: REPORT ONLY. No tolerance is applied; nothing passes or fails.")
        print(f"executable: {exe}\ncompiler:   {rec['driver_compiler']}\nflags:      {rec['driver_flags']}")
        for k in pc.RUNTIME_KEYS:
            print(f"{k + ':':<20}{rt[k] or 'not recorded'}")
        out.mkdir(parents=True, exist_ok=True)
        for c in cases:
            committed, dirs = run_case(exe, c, args.cases_dir / f"{c}.in", out)
            print_case(c, committed, dirs)
    except SetupError as e:
        sys.stdout.flush()
        print(f"ERROR: {e}", file=sys.stderr)
        return 2
    except OSError as e:
        sys.stdout.flush()
        print(f"ERROR: {type(e).__name__}: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())

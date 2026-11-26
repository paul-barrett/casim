#!/usr/bin/env python3
"""Compare two output directories of casim_column_driver (Python 3 stdlib only).

Usage: compare_outputs.py [--rtol R] [--atol A] [--group G] [--files REGEX]
                          [--all] [--top N] DIR_A DIR_B

DIR_A is the candidate and DIR_B the reference. A value passes if
|a-b| <= atol + rtol*|b|. The defaults (rtol=atol=0) test for identical values.

Per file: byte-identical?, number of differing values, max|a-b|,
max|a-b| / max|b| over the file (field-normalised), and the first (time, level)
that differs. run_info.txt is never compared (date and command line differ).
Non-numeric files (input.in) are compared byte for byte.

--group prognostic  compares only qv, theta and q1..q13 (double precision)
--group diagnostic  compares everything else (casdiags fields are single
                    precision; also time, height and the static profile)
--files REGEX       further restricts the comparison to file names matching
                    REGEX (re.search), e.g. to use a different atol per unit
                    class (mass mixing ratios, numbers per kg).
Exit codes: 0 pass, 1 differences beyond tolerance, 2 usage error or the two
directories do not hold the same files with the same shapes.
"""
import argparse
import math
import re
import sys
from pathlib import Path

SKIP = {"run_info.txt"}
PROGNOSTIC = re.compile(r"^(qv|theta|q\d+_\w+)\.txt$")


def group_of(name):
    return "prognostic" if PROGNOSTIC.match(name) else "diagnostic"


def read_table(path):
    """Return a list of rows of floats, or None if the file is not numeric."""
    try:
        return [[float(x) for x in line.split()] for line in path.read_text().splitlines() if line.strip()]
    except ValueError:
        return None


def compare_file(name, da, db, rtol, atol, times):
    """Return a result dict; raises ValueError on a shape mismatch."""
    ba, bb = (da / name).read_bytes(), (db / name).read_bytes()
    res = {"name": name, "group": group_of(name), "identical": ba == bb,
           "ndiff": 0, "nbad": 0, "maxabs": 0.0, "norm": 0.0, "first": None, "numeric": True}
    if res["identical"]:
        return res
    ta, tb = read_table(da / name), read_table(db / name)
    if ta is None or tb is None:
        res.update(numeric=False, ndiff=1, nbad=1)
        return res
    if [len(r) for r in ta] != [len(r) for r in tb]:
        raise ValueError(f"{name}: different shape ({len(ta)} vs {len(tb)} rows, or different column counts)")
    fmax = max((abs(v) for row in tb for v in row), default=0.0)
    for i, (ra, rb) in enumerate(zip(ta, tb)):
        for j, (a, b) in enumerate(zip(ra, rb)):
            if a == b:
                continue
            nan = math.isnan(a) or math.isnan(b)
            if math.isnan(a) and math.isnan(b):
                continue
            d = math.inf if nan else abs(a - b)
            res["ndiff"] += 1
            res["maxabs"] = max(res["maxabs"], d)
            if not d <= atol + rtol * abs(b):
                res["nbad"] += 1
            if res["first"] is None:
                t = times[i] if times is not None and len(times) == len(ta) else None
                res["first"] = (i, j, t)
    if fmax > 0:
        res["norm"] = res["maxabs"] / fmax
    elif res["maxabs"] > 0:
        res["norm"] = math.inf
    return res


def fmt_first(f):
    if f is None:
        return "-"
    i, j, t = f
    if t is None:
        return f"row {i + 1}, col {j + 1}"
    return f"t={t:g} (row {i + 1}), level {j + 1}"


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("dir_a", type=Path, help="candidate output directory")
    p.add_argument("dir_b", type=Path, help="reference output directory")
    p.add_argument("--rtol", type=float, default=0.0)
    p.add_argument("--atol", type=float, default=0.0)
    p.add_argument("--group", choices=("all", "prognostic", "diagnostic"), default="all")
    p.add_argument("--files", metavar="REGEX", default=None, help="only compare file names matching REGEX")
    p.add_argument("--all", action="store_true", help="list identical files too")
    p.add_argument("--top", type=int, default=5, help="number of worst files in the summary")
    try:
        args = p.parse_args(argv)
    except SystemExit as e:
        return 2 if e.code else 0
    if args.rtol < 0 or args.atol < 0:
        print("ERROR: --rtol and --atol must be >= 0", file=sys.stderr)
        return 2
    try:
        select = re.compile(args.files) if args.files else None
    except re.error as e:
        print(f"ERROR: bad --files regex: {e}", file=sys.stderr)
        return 2
    for d in (args.dir_a, args.dir_b):
        if not d.is_dir():
            print(f"ERROR: {d} is not a directory", file=sys.stderr)
            return 2

    def names(d):
        return {f.name for f in d.iterdir() if f.is_file() and f.name not in SKIP}
    na, nb = names(args.dir_a), names(args.dir_b)
    if na != nb:
        print("ERROR: the directories hold different files", file=sys.stderr)
        for n in sorted(na - nb):
            print(f"  only in A: {n}", file=sys.stderr)
        for n in sorted(nb - na):
            print(f"  only in B: {n}", file=sys.stderr)
        return 2

    times = None
    if "time.txt" in nb:
        t = read_table(args.dir_b / "time.txt")
        if t and all(len(r) == 1 for r in t):
            times = [r[0] for r in t]

    results = []
    try:
        for name in sorted(na):
            if args.group in ("all", group_of(name)) and (select is None or select.search(name)):
                results.append(compare_file(name, args.dir_a, args.dir_b, args.rtol, args.atol, times))
    except ValueError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2

    print(f"A (candidate): {args.dir_a}\nB (reference): {args.dir_b}")
    print(f"group={args.group} rtol={args.rtol:g} atol={args.atol:g}  (pass: |a-b| <= atol + rtol*|b|)\n")
    print(f"{'file':<22}{'bytes=':<8}{'ndiff':>7}{'nfail':>7}{'max|a-b|':>12}{'max/max|b|':>12}  first difference")
    for r in results:
        if r["identical"] and not args.all:
            continue
        first = "non-numeric file differs" if not r["numeric"] else fmt_first(r["first"])
        print(f"{r['name']:<22}{'yes' if r['identical'] else 'NO':<8}{r['ndiff']:>7}{r['nbad']:>7}"
              f"{r['maxabs']:>12.3e}{r['norm']:>12.3e}  {first}")

    nid = sum(r["identical"] for r in results)
    differing = [r for r in results if not r["identical"]]
    failing = [r for r in results if r["nbad"]]
    print(f"\nfiles compared: {len(results)}; bitwise identical: {nid}; "
          f"differing: {len(differing)}; beyond tolerance: {len(failing)}")
    if differing:
        print(f"worst {min(args.top, len(differing))} by max|a-b|/max|b|:")
        for r in sorted(differing, key=lambda r: (r["norm"], r["maxabs"]), reverse=True)[:args.top]:
            print(f"  {r['name']:<22}{r['norm']:.3e}  ({r['group']})")
    ok = not failing
    print("RESULT: " + ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

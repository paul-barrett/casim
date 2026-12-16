#!/usr/bin/env python3
"""Report how the driver output changes when only the microphysics substep length changes (Python 3 stdlib only).

Usage: report_substeps.py --exe EXE --out OUTDIR [--case NAME ...] [--steps 10,5,2.5] [--cases-dir DIR]

REPORT ONLY: no tolerance is applied, nothing passes or fails and no convergence is claimed. The
differences are the scheme's time-truncation sensitivity, not an error. nsubsteps =
max(1, ceiling(dt / max_step_length)) (src/micro_main.F90:1017); max_sed_length is not varied.
Per case EXE is run on the committed input (OUTDIR/<case>_committed) and on one variant per
setting of &overrides max_step_length (OUTDIR/<case>_step<value>.in and _step<value>), plus the
control value 10 (the default, src/mphys_switches.F90:222) if it is not in --steps. The
max_step_length line of every variant's run_info.txt must show the intended value.
  control     the variant with max_step_length = 10 equals committed in every file except input.in
              and run_info.txt, bitwise
  comparison  each setting against the previous one in --steps order (candidate = the later one),
              per file with compare_outputs.compare_file at rtol=atol=0, grouped by the classes of
              check_kgo.py (used only to group files); input.in and run_info.txt are excluded.
              norm = max|a-b| / max|b| over the whole file (b = the earlier setting); the last-time
              norm uses the same denominator and only the last output row.
  ratio       for the ten files with the largest norm in the first pair, norm(second pair) /
              norm(first pair); no order of convergence is claimed
  surface     the last setting against the first for surface_rain, _snow and _graup
EXE needs EXE.build_info.txt beside it (written by offline/build_driver.sh).
OUTDIR must be outside the repository and must not already hold output for the cases.

Exit codes: 0 the report was produced (a FAILED control is shown in the text), 2 setup or usage error.
"""
import argparse
import math
import os
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True  # before the first import: keep the repository free of __pycache__
import property_common as pc  # noqa: E402
from property_common import SetupError  # noqa: E402

CASES = ("ref_idealised", "warm_cloud")
DEFAULT_STEPS = "10,5,2.5"
CONTROL = 10.0  # the default max_step_length
EXCLUDED = ("input.in", "run_info.txt")
SURFACE = ("surface_rain.txt", "surface_snow.txt", "surface_graup.txt")
TOP = 10
NO_TOLERANCE = "No tolerance is applied; nothing passes or fails; no convergence is claimed."


def parse_steps(text):
    values = []
    for tok in text.split(","):
        try:
            v = float(tok)
        except ValueError:
            raise SetupError(f"--steps: '{tok}' is not a number")
        if not (math.isfinite(v) and v > 0):
            raise SetupError(f"--steps: '{tok}' is not a positive finite number")
        values.append(v)
    if len(values) < 2:
        raise SetupError("--steps needs at least two values")
    if len(set(values)) != len(values):
        raise SetupError(f"--steps: repeated value in '{text}'")
    return values


def class_of(name):
    for cls, regex, _rtol, _atol in pc.CLASSES:
        if regex is None or re.search(regex, name):  # the table ends with the catch-all class
            return cls


def check_step(run_dir, want):
    info = Path(run_dir) / "run_info.txt"
    m = re.search(r"^\s*max_step_length\s*=\s*(\S+)", info.read_text(), re.MULTILINE)
    try:
        got = float(m[1]) if m else None
    except ValueError:
        got = None
    if got != want:
        raise SetupError(f"{info}: max_step_length is {m[1] if m else 'missing'}, intended {want:g}")


def run_case(exe, case, case_file, out, steps):
    """Run the committed input and the variants; return {None: committed dir, value: variant dir}."""
    text = case_file.read_text()
    dirs = {None: out / f"{case}_committed"}
    pc.run_driver(exe, case_file, dirs[None])
    for v in steps + ([CONTROL] if CONTROL not in steps else []):
        inp = out / f"{case}_step{v:g}.in"
        inp.write_text(pc.write_variant(text, overrides={"max_step_length": repr(v)}))
        dirs[v] = out / f"{case}_step{v:g}"
        pc.run_driver(exe, inp, dirs[v])
        check_step(dirs[v], v)
    return dirs


def control(da, db):
    """Names that differ (or are missing) between two runs, ignoring input.in and run_info.txt."""
    na = {n for n in pc.data_files(da) if n not in EXCLUDED}
    nb = {n for n in pc.data_files(db) if n not in EXCLUDED}
    bad = [f"{n}: only in one run" for n in sorted(na ^ nb)]
    bad += [f"{n}: bytes differ" for n in sorted(na & nb) if (da / n).read_bytes() != (db / n).read_bytes()]
    return len(na), bad


def last_norm(cand, ref, name):
    """max|a-b| over the last row of the file, divided by max|b| over the whole file; (abs, norm)."""
    tb = pc.read_table(ref / name)
    d = max(abs(x - y) for x, y in zip(pc.read_table(cand / name)[-1], tb[-1]))
    m = max(abs(v) for row in tb for v in row)
    return d, (d / m if m > 0 else (0.0 if d == 0 else math.inf))


def compare(cand, ref):
    """Per-file results of cand against ref, no tolerance."""
    times = [r[0] for r in pc.read_table(ref / "time.txt")]
    results = []
    for name in pc.data_files(ref):
        if name in EXCLUDED:
            continue
        if not (cand / name).is_file():
            raise SetupError(f"{cand / name} is missing")
        try:
            r = pc.compare_file(name, cand, ref, 0.0, 0.0, times)
        except ValueError as e:
            raise SetupError(str(e))
        if not r["numeric"]:
            raise SetupError(f"{name}: not a numeric table")
        r["class"] = class_of(name)
        r["last_abs"], r["last_norm"] = (0.0, 0.0) if r["identical"] else last_norm(cand, ref, name)
        results.append(r)
    return results


def fmt_ratio(num, den):
    return f"{num / den:.4g}" if math.isfinite(num) and math.isfinite(den) and den > 0 else "n/a"


def print_pair(label, results):
    print(f"\n  {label}: {len(results)} files, no tolerance")
    print(f"  {'class':<13}{'files':>6}{'differing':>10}  {'max|a-b|':>10} {'(file)':<22}{'norm':>10} {'(file)':<22}"
          f"{'last-time norm':>15} {'(file)':<22}")
    summary = {}
    for cls, *_ in pc.CLASSES:
        rs = [r for r in results if r["class"] == cls]
        if not rs:
            continue
        diff = [r for r in rs if not r["identical"]]
        wa = max(rs, key=lambda r: r["maxabs"])
        wn = max(rs, key=lambda r: (r["norm"], r["maxabs"]))
        wl = max(rs, key=lambda r: (r["last_norm"], r["last_abs"]))
        names = [(r["name"] if diff else "-") for r in (wa, wn, wl)]
        print(f"  {cls:<13}{len(rs):>6}{len(diff):>10}  {wa['maxabs']:>10.3e} {names[0]:<22}{wn['norm']:>10.3e} "
              f"{names[1]:<22}{wl['last_norm']:>15.3e} {names[2]:<22}")
        if diff:
            print(f"      first differing value of {wn['name']}: {pc.fmt_first(wn['first'])}")
        # norm is infinite when the reference file is identically zero and the candidate is not
        inf = [r["name"] for r in rs if math.isinf(r["norm"])]
        fin = [r for r in rs if math.isfinite(r["norm"])]
        fn = max(fin, key=lambda r: (r["norm"], r["maxabs"]), default=None)
        fl = max((r["last_norm"] for r in fin), default=0.0)
        if inf:
            print(f"      infinite norm (reference file identically zero): {', '.join(inf)}; largest finite norm "
                  f"{fn['norm'] if fn else 0.0:.3e}" + (f" in {fn['name']}" if fn and fn["norm"] else "")
                  + f", last-time {fl:.3e}")
        summary[cls] = (len(diff), len(rs), wa["maxabs"], fn["norm"] if fn else 0.0, fl, len(inf))
    nonfinite = sum(r["nonfinite_a"] + r["nonfinite_b"] for r in results)
    if nonfinite:
        print(f"  WARNING: {nonfinite} non-finite value(s) (NaN/Inf) in the compared files")
    return summary


def print_ratios(results1, results2, label1, label2):
    by_name = {r["name"]: r for r in results2}
    top = sorted((r for r in results1 if not r["identical"]), key=lambda r: (r["norm"], r["maxabs"]), reverse=True)[:TOP]
    print(f"\n  ratio norm({label2}) / norm({label1}) for the {len(top)} files with the largest norm in the first "
          "pair (a plain number; no order of convergence is claimed)")
    print(f"    {'file':<22}{'class':<13}{'norm first':>12}{'norm second':>13}{'ratio':>10}")
    for r in top:
        n2 = by_name[r["name"]]["norm"]
        print(f"    {r['name']:<22}{r['class']:<13}{r['norm']:>12.3e}{n2:>13.3e}{fmt_ratio(n2, r['norm']):>10}")


def print_surface(cand, ref, label):
    print(f"\n  precipitation reaching the surface, {label} (a = the first-named setting, b = the second): all output rows, "
          "sum = sum of the sampled values over all rows (orientation only)")
    print(f"    {'file':<18}{'max a':>11}{'max b':>11}{'max|a-b|':>11}{'norm':>10}"
          f"{'sum a':>12}{'sum b':>12}{'sum a-b':>11}{'(a-b)/b':>10}")
    for name in SURFACE:
        ta = [r[0] for r in pc.read_table(cand / name)]
        tb = [r[0] for r in pc.read_table(ref / name)]
        if len(ta) != len(tb):
            raise SetupError(f"{name}: different number of rows in the two runs")
        d = max(abs(x - y) for x, y in zip(ta, tb))
        mb = max(abs(v) for v in tb)
        sa, sb = sum(ta), sum(tb)
        print(f"    {name:<18}{max(ta):>11.3e}{max(tb):>11.3e}{d:>11.3e}{fmt_ratio(d, mb):>10}"
              f"{sa:>12.4e}{sb:>12.4e}{sa - sb:>11.3e}{fmt_ratio(sa - sb, abs(sb)):>10}")


def print_case(case, dirs, steps):
    rec = pc.read_record(dirs[None] / "run_info.txt", ("dt", "nsteps"))
    dt = float(rec["dt"])
    committed = re.search(r"^\s*max_step_length\s*=\s*\S+\s*\(before overrides:\s*(\S+)\)",
                          (dirs[None] / "run_info.txt").read_text(), re.MULTILINE)
    print(f"\ncase {case}: dt = {dt:g} s, nsteps = {rec['nsteps']}; committed max_step_length = "
          f"{float(committed[1]):g} s" if committed else f"\ncase {case}: dt = {dt:g} s, nsteps = {rec['nsteps']}")
    print("  substeps per step = max(1, ceiling(dt / max_step_length)): "
          + ", ".join(f"{v:g} s -> {max(1, math.ceil(dt / v))}" for v in steps))
    nfiles, bad = control(dirs[CONTROL], dirs[None])
    print(f"  control (max_step_length = {CONTROL:g} vs committed, {nfiles} files, all but input.in and run_info.txt): "
          + ("bitwise identical" if not bad else f"FAILED, {len(bad)} difference(s)"))
    for line in bad[:TOP]:
        print(f"    {line}")
    results, summary = [], []
    for earlier, later in zip(steps, steps[1:]):
        label = f"{later:g} s vs {earlier:g} s"
        results.append((label, compare(dirs[later], dirs[earlier])))
        summary.append((label, print_pair(label, results[-1][1])))
    if len(results) > 1:
        print_ratios(results[0][1], results[1][1], results[0][0], results[1][0])
    print_surface(dirs[steps[-1]], dirs[steps[0]], f"{steps[-1]:g} s vs {steps[0]:g} s")
    return summary


def print_summary(summaries):
    print(f"\nsummary for Q-S3: per case, pair and class (files differing / files, max|a-b|, max norm over all times and "
          f"at the last time, both over files with a finite norm; files with an infinite norm counted apart). "
          f"{NO_TOLERANCE}")
    print(f"  {'case':<15}{'pair':<14}{'class':<13}{'differing':>10}{'max|a-b|':>11}{'norm':>11}{'last-time':>11}{'inf norm':>9}")
    for case, pairs in summaries:
        for label, by_class in pairs:
            for cls, (nd, nf, ma, nn, ln, ninf) in by_class.items():
                print(f"  {case:<15}{label:<14}{cls:<13}{f'{nd}/{nf}':>10}{ma:>11.3e}{nn:>11.3e}{ln:>11.3e}{ninf:>9}")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--exe", type=Path, required=True, help="built casim_column_driver (EXE.build_info.txt beside it)")
    p.add_argument("--out", type=Path, required=True, help="scratch directory outside the repository")
    p.add_argument("--case", action="append", metavar="NAME", help=f"case to run (default: {' '.join(CASES)})")
    p.add_argument("--steps", default=DEFAULT_STEPS, metavar="LIST",
                   help=f"comma-separated max_step_length values in seconds (default: {DEFAULT_STEPS})")
    p.add_argument("--cases-dir", type=Path, default=pc.REPO / "offline" / "cases")
    try:
        args = p.parse_args(argv)
    except SystemExit as e:
        return 2 if e.code else 0
    try:
        steps = parse_steps(args.steps)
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
        existing = [q for c in cases for pat in ("committed*", "step*") for q in out.glob(f"{c}_{pat}")]
        if existing:
            raise SetupError(f"{existing[0]} already exists; use a new --out directory")
        print(f"Substep sensitivity (max_step_length {', '.join(f'{v:g}' for v in steps)} s): REPORT ONLY. {NO_TOLERANCE}")
        print("The tolerance classes of check_kgo.py are used only to group files. Differences are the scheme's "
              "time-truncation sensitivity, not an error.")
        print(f"executable: {exe}\ncompiler:   {rec['driver_compiler']}\nflags:      {rec['driver_flags']}")
        for k in pc.RUNTIME_KEYS:
            print(f"{k + ':':<20}{rt[k] or 'not recorded'}")
        out.mkdir(parents=True, exist_ok=True)
        summaries = []
        for c in cases:
            dirs = run_case(exe, c, args.cases_dir / f"{c}.in", out, steps)
            summaries.append((c, print_case(c, dirs, steps)))
        print_summary(summaries)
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

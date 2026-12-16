#!/usr/bin/env python3
"""Report the total water and energy residuals of the driver output with sedimentation off (Python 3 stdlib only).

Usage: report_water_energy.py --exe EXE --out OUTDIR [--case NAME ...] [--cases-dir DIR]

REPORT ONLY: no tolerance is applied and nothing passes or fails. Per case EXE is run once on a
variant of the committed input with l_sed=.false. (written to OUTDIR/<case>_nosed.in, output in
OUTDIR/<case>_nosed). Before anything is computed the run must show l_sed = .false. in run_info.txt
and exactly zero surface_rain.txt, surface_snow.txt and surface_graup.txt (sedimentation really off).
For each output step n (row n minus row n-1) and level k:
  water   Rw  = dqv + dql + dqr + dqi + dqs + dqg
  energy  Rth = dtheta - (Lv (dql+dqr) + Ls (dqi+dqs+dqg)) / (cp exner)   (src/sum_procs.F90:249-254)
Differences, sums and quotients are exact rational arithmetic on the values read from the files.
EXE needs EXE.build_info.txt beside it (written by offline/build_driver.sh).
OUTDIR must be outside the repository and must not already hold output for the cases.

Exit codes: 0 the report was produced, 2 setup or usage error (including the l_sed and surface checks).
"""
import argparse
import math
import os
import re
import sys
from fractions import Fraction
from pathlib import Path

sys.dont_write_bytecode = True  # before the first import: keep the repository free of __pycache__
import property_common as pc  # noqa: E402
from property_common import SetupError  # noqa: E402

CASES = ("ref_idealised", "warm_cloud")
# Constants as the source defines them (all exactly representable in single precision):
#   cp  src/mphys_constants.F90:27  real :: cp = 1005.0        (default real)
#   Lv  src/mphys_constants.F90:45  real(wp), parameter :: Lv = 0.2501e7
#   Ls  src/mphys_constants.F90:46  real(wp), parameter :: Ls = 0.2835e7
CONSTANTS = (("cp", 1005.0), ("Lv", 0.2501e7), ("Ls", 0.2835e7))
CP, LV, LS = (Fraction(v) for _, v in CONSTANTS)
WATER = (("qv", "qv.txt", None), ("ql", "q1_ql.txt", LV), ("qr", "q2_qr.txt", LV),
         ("qi", "q6_qi.txt", LS), ("qs", "q7_qs.txt", LS), ("qg", "q8_qg.txt", LS))
SURFACE = ("surface_rain.txt", "surface_snow.txt", "surface_graup.txt")
EPS = 2.2e-16  # the files carry 17 significant digits
SCALED = (1e-15, 1e-12, 1e-9)
UNITS = (1.0, 1e3)
TOP = 10
QUANTITIES = (("water", "Rw", "kg/kg"), ("energy", "Rth", "K"))
NO_TOLERANCE = "No tolerance is applied; nothing passes or fails."


def read_float_table(path):
    table = pc.read_table(path)
    if not table or any(len(r) != len(table[0]) for r in table):
        raise SetupError(f"{path}: not a rectangular numeric table")
    if not all(math.isfinite(v) for r in table for v in r):
        raise SetupError(f"{path}: contains NaN or Inf")
    return table


def load_run(run_dir):
    """Tables of the water files, theta and exner of a run (checked for equal shape)."""
    run_dir = Path(run_dir)
    tabs = {n: read_float_table(run_dir / f) for n, f, _ in WATER}
    tabs["theta"] = read_float_table(run_dir / "theta.txt")
    exner = read_float_table(run_dir / "exner.txt")
    shape = (len(tabs["theta"]), len(tabs["theta"][0]))
    for name, t in list(tabs.items()) + [("exner", exner)]:
        if (len(t), len(t[0])) != shape:
            raise SetupError(f"{run_dir}: {name} has shape {(len(t), len(t[0]))}, theta has {shape}")
    if shape[0] < 2:
        raise SetupError(f"{run_dir}: fewer than two rows, no step to difference")
    if any(r != exner[0] for r in exner):
        raise SetupError(f"{run_dir / 'exner.txt'}: exner changes with time, the formula assumes it does not")
    tabs["exner"] = exner[0]
    return tabs


def residuals(tabs):
    """One dict per (step, level) with the exact differences, residuals and their scales."""
    nrows, nz = len(tabs["theta"]), len(tabs["theta"][0])
    pts = []
    for n in range(1, nrows):
        for k in range(nz):
            d, big, cross = {}, 0.0, []
            for name, _f, _l in WATER:
                a, b = tabs[name][n - 1][k], tabs[name][n][k]
                d[name] = Fraction(b) - Fraction(a)
                big = max(big, abs(a), abs(b))
                if a > 0.0 and b == 0.0:
                    cross.append(name)
            ex = Fraction(tabs["exner"][k])
            dth = Fraction(tabs["theta"][n][k]) - Fraction(tabs["theta"][n - 1][k])
            expected = (LV * (d["ql"] + d["qr"]) + LS * (d["qi"] + d["qs"] + d["qg"])) / (CP * ex)
            # K-valued terms of the energy expression: theta and L q / (cp exner), both rows
            big_th = max(abs(tabs["theta"][n - 1][k]), abs(tabs["theta"][n][k]))
            for name, _f, lat in WATER:
                if lat is not None:
                    big_th = max(big_th, float(lat / (CP * ex)) * max(abs(tabs[name][n - 1][k]), abs(tabs[name][n][k])))
            pts.append({"n": n, "k": k + 1, "d": d, "dth": dth, "expected": expected,
                        "Rw": sum(d.values()), "Rth": dth - expected,
                        "den_w": sum(abs(v) for v in d.values()), "den_th": abs(expected),
                        "u_w": EPS * big, "u_th": EPS * big_th, "cross": cross,
                        "allzero": dth == 0 and all(v == 0 for v in d.values())})
    return pts


def argmax(items, key):
    """Largest by KEY; ties go to the lowest level, then the lowest step."""
    top = max(key(p) for p in items)
    return min((p for p in items if key(p) == top), key=lambda p: (p["k"], p["n"]))


def bins(n, parts=5):
    edges = [n * i // parts for i in range(parts + 1)]
    return [(edges[i] + 1, edges[i + 1]) for i in range(parts) if edges[i + 1] > edges[i]]


def pct(count, total):
    return f"{count}/{total} ({100.0 * count / total:.3g} %)" if total else "0/0"


def where(p):
    return f"step {p['n']}, level {p['k']}"


def quantity_stats(pts, rkey, den, unit):
    """Print the statistics of one residual and return the numbers for the summary."""
    r = {id(p): float(p[rkey]) for p in pts}
    absr = lambda p: abs(r[id(p)])  # noqa: E731
    live = [p for p in pts if not p["allzero"]]
    zden = [p for p in live if p[den] == 0]
    scaled = [(p, float(abs(p[rkey]) / p[den])) for p in live if p[den] != 0]
    print(f"    points: {len(pts)}; all terms exactly zero (skipped from the scaled statistics): "
          f"{len(pts) - len(live)}; other zero denominator (not scaled): {len(zden)}"
          + (f", max |R| there {max(absr(p) for p in zden):.3e}" if zden else ""))
    peak = argmax(pts, absr)
    rms = math.sqrt(sum(v * v for v in r.values()) / len(pts))
    print(f"    max |R| = {absr(peak):.3e} {unit} at {where(peak)} (lowest level of the maximum); "
          f"RMS R over all points = {rms:.3e} {unit}")
    print("    max |R| by step range:")
    for a, b in bins(max(p["n"] for p in pts)):
        s = [p for p in pts if a <= p["n"] <= b]
        m = argmax(s, absr)
        print(f"      steps {a:>3}-{b:<3} {absr(m):>11.3e}  " + (f"at {where(m)}" if absr(m) else "(all zero)"))
    print("    max |R| by level range:")
    for a, b in bins(max(p["k"] for p in pts)):
        s = [p for p in pts if a <= p["k"] <= b]
        m = argmax(s, absr)
        print(f"      levels {a:>3}-{b:<3} {absr(m):>9.3e}  " + (f"at {where(m)}" if absr(m) else "(all zero)"))
    sc_max, fr = None, []
    if scaled:
        best = max(v for _, v in scaled)
        bp = min((p for p, v in scaled if v == best), key=lambda p: (p["k"], p["n"]))
        sc_max = (best, bp)
        fr = [sum(v > t for _, v in scaled) for t in SCALED]
        print("      points above, and of those how many have a hydrometeor going from > 0 to exactly 0 "
              "(hint for the clipping hypothesis, no causal claim):")
        for t, c in zip(SCALED, fr):
            n_cross = sum(1 for q, v in scaled if v > t and q["cross"])
            print(f"        above {t:g}: {pct(c, len(scaled))}, with such a transition: {n_cross}")
        print(f"        all scaled points: {len(scaled)}, with such a transition: "
              f"{sum(1 for q, _ in scaled if q['cross'])}")
    else:
        print("    scaled residual: no point with a nonzero denominator")
    ukey = "u_w" if rkey == "Rw" else "u_th"
    units = [(abs(float(p[rkey])) / p[ukey], p) for p in live]
    if units:
        mu = max(v for v, _ in units)
        print(f"    rounding scale (orientation, not a threshold): |R| / (2.2e-16 x largest |value| involved), "
              f"{len(units)} points: max {mu:.3e} units; above 1: {pct(sum(v > 1 for v, _ in units), len(units))}; "
              f"above 1e3: {pct(sum(v > 1e3 for v, _ in units), len(units))}")
    print(f"    worst {TOP} points by |R|:")
    worst = sorted(pts, key=lambda p: (-absr(p), p["k"], p["n"]))[:TOP]
    for p in worst:
        if rkey == "Rw":
            terms = " ".join(f"d{n}={float(p['d'][n]):.6e}" for n, _f, _l in WATER)
        else:
            terms = (f"dtheta={float(p['dth']):.9e} expected={float(p['expected']):.9e} "
                     + " ".join(f"d{n}={float(p['d'][n]):.3e}" for n, _f, _l in WATER[1:]))
        tr = ",".join(p["cross"]) if p["cross"] else "none"
        print(f"      step {p['n']:>3} level {p['k']:>3} R={r[id(p)]:+.3e}  {terms}  >0 to 0: {tr}")
    return {"max": absr(peak), "scaled": sc_max, "fractions": fr, "nscaled": len(scaled)}


def print_case(label, pts, info):
    print(f"\ncase {label}: {info}")
    summary = {}
    for (title, rkey, unit), den in zip(QUANTITIES, ("den_w", "den_th")):
        print(f"\n  {title} residual {rkey} [{unit}]")
        summary[rkey] = quantity_stats(pts, rkey, den, unit)
    return summary


def print_summary(summaries):
    print("\nsummary for Q-S1 (scaled = |R| / denominator over points with a nonzero denominator; "
          f"{NO_TOLERANCE})")
    print(f"  {'case':<15}{'R':<5}{'max|R|':>11}{'max scaled':>12}{'scaled pts':>11}"
          + "".join(f"{'> ' + f'{t:g}':>11}" for t in SCALED))
    for label, s in summaries:
        for rkey in ("Rw", "Rth"):
            e = s[rkey]
            ms = f"{e['scaled'][0]:.3e}" if e["scaled"] else "-"
            fr = "".join(f"{c / e['nscaled']:>11.3g}" for c in e["fractions"]) if e["scaled"] else "-"
            print(f"  {label:<15}{rkey:<5}{e['max']:>11.3e}{ms:>12}{e['nscaled']:>11}{fr}")


def print_header(exe_line=None):
    print(f"Total water and energy residuals with l_sed=.false.: REPORT ONLY. {NO_TOLERANCE}")
    print("constants (src/mphys_constants.F90), exact in single and double precision:")
    for name, value in CONSTANTS:
        print(f"  {name} = {value!r}")
    if exe_line:
        print(exe_line, end="")


def check_sed_off(run_dir):
    """Raise SetupError unless run_info.txt shows l_sed = .false. and the three surface files are all zero."""
    info = Path(run_dir) / "run_info.txt"
    m = re.search(r"^\s*l_sed\s*=\s*(\.\w+\.)", info.read_text(), re.MULTILINE)
    if not m or m[1] != ".false.":
        raise SetupError(f"l_sed check failed: {info} shows l_sed = {m[1] if m else 'nothing'}, intended .false.")
    for name in SURFACE:
        table = read_float_table(Path(run_dir) / name)
        nonzero = [(i, j + 1, v) for i, row in enumerate(table) for j, v in enumerate(row) if v != 0.0]
        if nonzero:
            i, j, v = nonzero[0]
            raise SetupError(f"surface check failed: {Path(run_dir) / name} has {len(nonzero)} nonzero value(s), "
                             f"first row {i} column {j}: {v!r}; sedimentation is not off")


def run_case(exe, case, case_file, out):
    inp = out / f"{case}_nosed.in"
    inp.write_text(pc.write_variant(case_file.read_text(), overrides={"l_sed": False}))
    run_dir = out / f"{case}_nosed"
    pc.run_driver(exe, inp, run_dir)
    check_sed_off(run_dir)
    rec = pc.read_record(run_dir / "run_info.txt", ("l_tendency", "dt", "nsteps"))
    step = re.search(r"max_step_length\s*=\s*(\S+)", (run_dir / "run_info.txt").read_text())
    pts = residuals(load_run(run_dir))
    return pts, (f"l_tendency = {rec['l_tendency']} (as committed), dt = {float(rec['dt']):g} s, nsteps = {rec['nsteps']}, "
                 f"max_step_length = {float(step[1]) if step else float('nan'):g} s, l_sed = .false. (run_info.txt), surface_rain/snow/graup "
                 "exactly zero")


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
        existing = [q for c in cases for q in (out / f"{c}_nosed", out / f"{c}_nosed.in") if q.exists()]
        if existing:
            raise SetupError(f"{existing[0]} already exists; use a new --out directory")
        lines = f"executable: {exe}\ncompiler:   {rec['driver_compiler']}\nflags:      {rec['driver_flags']}\n"
        lines += "".join(f"{k + ':':<20}{rt[k] or 'not recorded'}\n" for k in pc.RUNTIME_KEYS)
        print_header(lines)
        out.mkdir(parents=True, exist_ok=True)
        summaries = []
        for c in cases:
            pts, text = run_case(exe, c, args.cases_dir / f"{c}.in", out)
            summaries.append((c, print_case(c, pts, text)))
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

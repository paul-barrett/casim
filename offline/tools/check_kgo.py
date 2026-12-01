#!/usr/bin/env python3
"""Check a built casim_column_driver against the committed KGO (Python 3 stdlib only).

Usage: check_kgo.py --exe EXE --out OUTDIR [--mode exact|tolerance|auto]
                    [--case NAME ...] [--cases-dir DIR] [--kgo-dir DIR]

For each case the tool extracts kgo/<case>/output.tar.xz into OUTDIR, verifies
MANIFEST.sha256, runs EXE on <cases-dir>/<case>.in and compares the output with
compare_outputs.py, one line per tolerance class. The KGO is only ever read.
EXE is not built here: see "Automated check" in offline/kgo/README.md.

The compiler identity is the family and dotted version from the recorded version
line (e.g. "GNU Fortran 11.5.0"), together with FC. The distribution suffix and
build date, e.g. "(Red Hat 11.5.0-17)" and "20240719", are informational: a
difference there alone is reported as a NOTE and does not stop the check.

--mode exact      same compiler identity, FC and flags as the KGO build; every
                  class must be bitwise identical
--mode tolerance  same compiler identity and FC, flags differing at most in the
                  -O level
--mode auto       identical full toolchain: exact (a non-bitwise result is a FAIL).
                  Same identity but different package string: exact first; if
                  every class is bitwise identical, PASS ("MATCH: bitwise"),
                  otherwise the tolerance classes decide on the same output and
                  a pass is reported as "MATCH: within tolerance, NOT bitwise".
                  Different identity or flags: refused (exit 2).
The recorded runtime environment (driver_glibc, driver_libgfortran, driver_cpu in
the build records; "not recorded" if absent) is printed for information. If a
bitwise comparison fails and any recorded value differs from the KGO's, or the
KGO has none, a HINT line says exact mode may not hold on another environment.
These values never change the mode, the classes or the result.

OUTDIR must be outside the repository and must not already hold output for the
selected cases (nothing is overwritten).

Exit codes: 0 PASS, 1 beyond tolerance (RESULT: FAIL), 2 setup or usage error.
"""
import argparse
import contextlib
import hashlib
import io
import lzma
import os
import re
import subprocess
import sys
import tarfile
from pathlib import Path
from typing import NamedTuple

TOOLS = Path(__file__).resolve().parent
REPO = TOOLS.parents[1]
sys.dont_write_bytecode = True  # keep the repository free of __pycache__
sys.path.insert(0, str(TOOLS))
import compare_outputs  # noqa: E402

CASES = ("ref_idealised", "warm_cloud")

# Single table of tolerance classes: (name, file regex or None, rtol, atol).
# These are the five commands of offline/kgo/README.md, with the profile files
# split off the diagnostic class. "profile" (setup of the column, not microphysics
# output) must match exactly: confirmed by the owner (review R5, Q-O2).
PROFILE_FILES = r"^(time|height|w|rho|pressure|exner)\.txt$"
CLASSES = (
    ("mass", r"^(qv|q1_ql|q2_qr|q6_qi|q7_qs|q8_qg)\.txt$", 1e-12, 1e-15),
    ("number", r"^(q3_nl|q4_nr|q9_ni|q10_ns|q11_ng)\.txt$", 1e-12, 1e-6),
    ("theta", r"^theta\.txt$", 1e-12, 0.0),
    ("third_moment", r"^(q5_m3r|q12_m3s|q13_m3g)\.txt$", 0.0, 0.0),
    ("profile", PROFILE_FILES, 0.0, 0.0),
    ("diagnostic", None, 1e-6, 1e-15),  # every other diagnostic file
)


class SetupError(Exception):
    pass


def read_record(path, keys):
    """Return {key: value} for the first 'key: value' line of each wanted key."""
    found = {}
    for line in path.read_text().splitlines():
        k, sep, v = line.partition(":")
        if sep and k in keys and k not in found:
            found[k] = v.strip()
    missing = [k for k in keys if k not in found]
    if missing:
        raise SetupError(f"{path}: no {', '.join(missing)} line")
    return found


RUNTIME_KEYS = ("driver_glibc", "driver_libgfortran", "driver_cpu")  # informational, absent in older records


class Toolchain(NamedTuple):
    ident: tuple    # (driver compiler identity, library compiler identity, FC)
    package: tuple  # (driver, library) full version lines, with package suffix and build date
    flags: tuple    # sorted, without -I/-J paths and the -O level
    levels: tuple   # -O levels of the driver and library flags


def compiler_identity(line):
    """Family and dotted version of a version line: 'GNU Fortran (GCC) 11.5.0 20240719 (Red Hat 11.5.0-17)'
    gives 'GNU Fortran 11.5.0'. A line without a dotted version is its own identity."""
    bare = re.sub(r"\([^)]*\)", " ", line)
    m = re.search(r"\d+(?:\.\d+)+", bare)
    return f"{' '.join(bare[:m.start()].split())} {m.group()}".strip() if m else line


def runtime_record(path):
    """{key: value or None} for the runtime keys; a record without them (or with an empty value) is not an error."""
    found = {k: None for k in RUNTIME_KEYS}
    for line in path.read_text().splitlines():
        k, sep, v = line.partition(":")
        if sep and k in found and found[k] is None:
            found[k] = v.strip() or None
    return found


def toolchain(path):
    """Toolchain from a build record: compiler identity (including the FC command), package strings, flags, -O levels.

    The identity includes the FC command: build_casim.sh takes extra flags (e.g. -march=native)
    only through a wrapper given as FC, and they are not otherwise recorded.
    """
    r = read_record(path, ("driver_compiler", "driver_flags", "compiler", "FC", "flags"))
    flags, levels = [], []
    for key in ("driver_flags", "flags"):
        toks, skip = r[key].split(), False
        for t in toks:
            if skip:
                skip = False
            elif t in ("-I", "-J"):
                skip = True
            elif t[:2] in ("-I", "-J"):
                continue
            elif re.fullmatch(r"-O[0-3sg]?", t):
                levels.append(t)
            else:
                flags.append(t)
        flags.append("|")
    ident = (compiler_identity(r["driver_compiler"]), compiler_identity(r["compiler"]), r["FC"])
    return Toolchain(ident, (r["driver_compiler"], r["compiler"]), tuple(sorted(flags)), tuple(levels))


def decide_mode(mode, exe_tc, kgo_tc):
    """Return (mode to run, description, package difference text, fall back to tolerance if not bitwise).

    The package difference text is empty when the package strings are equal.
    """
    same_compiler, same_flags = exe_tc.ident == kgo_tc.ident, exe_tc.flags == kgo_tc.flags
    same_levels, same_package = exe_tc.levels == kgo_tc.levels, exe_tc.package == kgo_tc.package
    package_diff = "; ".join(f"exe '{e}', KGO '{k}'"
                             for e, k in sorted(set(zip(exe_tc.package, kgo_tc.package))) if e != k)
    if not same_compiler:
        what = (f"different compiler (exe: {exe_tc.package[0]}, FC={exe_tc.ident[2]}; "
                f"KGO: {kgo_tc.package[0]}, FC={kgo_tc.ident[2]})")
    elif not same_flags:
        what = "flags differ from the KGO build in more than the -O level"
    elif not same_levels:
        what = (f"same compiler and flags, -O level differs (exe {' '.join(sorted(set(exe_tc.levels)))}; "
                f"KGO {' '.join(sorted(set(kgo_tc.levels)))})")
    elif not same_package:
        what = f"same compiler ({exe_tc.ident[0]}), FC and flags; package string differs"
    else:
        what = "identical to the KGO toolchain"
    exact_ok = same_compiler and same_flags and same_levels
    # no fallback when the full toolchain is identical: a non-bitwise result is then a failure
    fallback = mode == "auto" and exact_ok and not same_package
    chosen = ("exact" if exact_ok else "tolerance") if mode == "auto" else mode
    if chosen == "exact" and not exact_ok:
        raise SetupError(f"exact mode needs the same compiler and flags as the KGO build: {what}")
    if chosen == "tolerance" and not (same_compiler and same_flags):
        raise SetupError(f"tolerance mode is only valid for the same compiler and flags apart from the -O level: {what}")
    return chosen, what, package_diff, fallback


def extract_kgo(case, kgo_dir, out):
    """Extract output.tar.xz under OUT and verify MANIFEST.sha256; return the output directory."""
    dest = out / f"kgo_{case}"
    if dest.exists():
        raise SetupError(f"{dest} already exists; use a new --out directory")
    with tarfile.open(kgo_dir / case / "output.tar.xz") as tar:
        members = tar.getmembers()
        for m in members:
            parts = Path(m.name).parts
            if not parts or parts[0] != "output" or ".." in parts or not (m.isfile() or m.isdir()):
                raise SetupError(f"{case}: unexpected entry '{m.name}' in output.tar.xz")
        dest.mkdir(parents=True)
        tar.extractall(dest, members=members, **({"filter": "data"} if hasattr(tarfile, "data_filter") else {}))
    odir = dest / "output"
    manifest = {}
    for line in (kgo_dir / case / "MANIFEST.sha256").read_text().splitlines():
        digest, _, name = line.partition("  ")
        manifest[name] = digest
    have = {p.name for p in odir.iterdir()}
    if have != set(manifest):
        raise SetupError(f"{case}: files in output.tar.xz and MANIFEST.sha256 differ: "
                         f"{sorted(have ^ set(manifest))[:5]}")
    bad = [n for n, d in manifest.items() if hashlib.sha256((odir / n).read_bytes()).hexdigest() != d]
    if bad:
        raise SetupError(f"{case}: KGO fails MANIFEST.sha256 for {len(bad)} file(s): {', '.join(sorted(bad)[:5])}")
    return odir


def run_driver(exe, case_file, run_dir):
    if run_dir.exists():
        raise SetupError(f"{run_dir} already exists; use a new --out directory")
    p = subprocess.run([str(exe), str(case_file), str(run_dir)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       universal_newlines=True)
    if p.returncode != 0:
        tail = "\n".join(p.stdout.strip().splitlines()[-12:])
        raise SetupError(f"driver exited with {p.returncode} on {case_file}:\n{tail}")


def compare_class(name, regex, rtol, atol, exclude, mode, run_dir, ref_dir):
    """Return (compared, identical, passed, detail text, warnings) for one tolerance class."""
    exact = mode == "exact"
    args = ["--rtol", "0" if exact else repr(rtol), "--atol", "0" if exact else repr(atol)]
    args += ["--files", regex] if regex else ["--group", "diagnostic"]
    args += ["--exclude", exclude] if exclude else []
    buf, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
        rc = compare_outputs.main(args + [str(run_dir), str(ref_dir)])
    if rc == 2:
        raise SetupError(f"class {name}: {err.getvalue().strip()}")
    text = buf.getvalue()
    m = re.search(r"files compared: (\d+); bitwise identical: (\d+)", text)
    compared, identical = int(m[1]), int(m[2])
    passed = rc == 0 and (not exact or identical == compared)
    warnings = [ln for ln in text.splitlines() if ln.startswith("WARNING")]
    return compared, identical, passed, text, warnings


def compare_classes(case, mode, run_dir, odir, diag_exclude, expected, detail=True):
    """Print one line per tolerance class; return True if every class passes."""
    total, ok = 0, True
    for name, regex, rtol, atol in CLASSES:
        compared, identical, passed, text, warnings = compare_class(
            name, regex, rtol, atol, diag_exclude if regex is None else None, mode, run_dir, odir)
        total += compared
        ok &= passed
        tol = "bitwise" if mode == "exact" else f"rtol={rtol:g} atol={atol:g}"
        print(f"  {name:<13}{compared:>4} files {identical:>4} identical  {tol:<24}{'PASS' if passed else 'FAIL'}")
        for w in warnings:
            print(f"    {w}")
        if not passed and detail:
            print("\n".join("    " + ln for ln in text.splitlines() if ln.strip()))
    if total != expected:
        raise SetupError(f"{case}: the classes cover {total} files but the KGO holds {expected}")
    return ok


def check_case(case, args, mode, fallback, odir, out):
    """Run the driver once and compare. Return (passed, bitwise): bitwise is None if no exact comparison was made."""
    case_file = args.cases_dir / f"{case}.in"
    if not case_file.is_file():
        raise SetupError(f"no input file {case_file}")
    run_dir = out / f"run_{case}"
    run_driver(args.exe, case_file, run_dir)
    variant = case_file.read_bytes() != (args.kgo_dir / case / "input.in").read_bytes()
    diag_exclude = PROFILE_FILES + (r"|^input\.in$" if variant else "")
    if variant:
        print(f"  NOTE: {case_file} differs from {args.kgo_dir / case / 'input.in'}; this is a variant of the KGO "
              "case and input.in is excluded from the comparison")
    expected = len(list(odir.iterdir())) - variant
    if not fallback:
        ok = compare_classes(case, mode, run_dir, odir, diag_exclude, expected)
        return ok, ok if mode == "exact" else None
    print("  exact comparison:")
    if compare_classes(case, "exact", run_dir, odir, diag_exclude, expected, detail=False):
        return True, True
    print("  tolerance comparison on the same output:")
    return compare_classes(case, "tolerance", run_dir, odir, diag_exclude, expected), False


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--exe", type=Path, required=True, help="built casim_column_driver (EXE.build_info.txt beside it)")
    p.add_argument("--out", type=Path, required=True, help="scratch directory outside the repository")
    p.add_argument("--mode", choices=("exact", "tolerance", "auto"), default="auto")
    p.add_argument("--case", action="append", metavar="NAME", help=f"case to check (default: {' '.join(CASES)})")
    p.add_argument("--cases-dir", type=Path, default=REPO / "offline" / "cases")
    p.add_argument("--kgo-dir", type=Path, default=REPO / "offline" / "kgo")
    try:
        args = p.parse_args(argv)
    except SystemExit as e:
        return 2 if e.code else 0
    try:
        out = args.out.resolve()
        if out == REPO or REPO in out.parents:
            raise SetupError(f"--out {out} is inside the repository {REPO}")
        cases = args.case or list(CASES)
        for c in cases:
            if not (args.kgo_dir / c / "output.tar.xz").is_file():
                raise SetupError(f"unknown case '{c}': no {args.kgo_dir / c / 'output.tar.xz'}")
        if not (args.exe.is_file() and os.access(args.exe, os.X_OK)):
            raise SetupError(f"--exe {args.exe} is not an executable file")
        args.exe = Path(os.path.abspath(args.exe))  # the driver finds its build record through argv[0]
        info = Path(str(args.exe) + ".build_info.txt")
        if not info.is_file():
            raise SetupError(f"no build record {info}; build with offline/build_driver.sh")
        exe_tc = toolchain(info)
        kgo_tc = toolchain(args.kgo_dir / cases[0] / "run_info.txt")
        for c in cases[1:]:
            if toolchain(args.kgo_dir / c / "run_info.txt") != kgo_tc:
                raise SetupError("the selected KGO cases were built with different toolchains")
        mode, what, package_diff, fallback = decide_mode(args.mode, exe_tc, kgo_tc)
        exe_rt, kgo_rt = runtime_record(info), runtime_record(args.kgo_dir / cases[0] / "run_info.txt")
        print(f"executable: {args.exe}")
        for k in RUNTIME_KEYS:
            print(f"  {k:<20}exe: {exe_rt[k] or 'not recorded'}\n  {'':<20}KGO: {kgo_rt[k] or 'not recorded'}")
        print(f"toolchain:  {what}\nmode:       {mode} (requested {args.mode}"
              + (", tolerance classes decide if not bitwise" if fallback else "") + ")")
        if package_diff:
            print(f"NOTE: compiler package differs, same compiler identity {exe_tc.ident[0]}: {package_diff}")
        exe_src = read_record(info, ("src_last_commit",))["src_last_commit"].split()[0]
        kgo_src = read_record(args.kgo_dir / cases[0] / "run_info.txt", ("src_last_commit",))["src_last_commit"].split()[0]
        if exe_src != kgo_src:
            print(f"NOTE: src was last changed in {exe_src} for this executable and in {kgo_src} for the KGO")
        out.mkdir(parents=True, exist_ok=True)
        refs = {c: extract_kgo(c, args.kgo_dir, out) for c in cases}
        print(f"KGO:        {len(cases)} case(s) extracted to {out} and verified against MANIFEST.sha256")
        results = []
        for c in cases:
            print(f"\ncase {c}")
            results.append(check_case(c, args, mode, fallback, refs[c], out))
    except SetupError as e:
        sys.stdout.flush()
        print(f"ERROR: {e}", file=sys.stderr)
        return 2
    except (OSError, tarfile.TarError, lzma.LZMAError, EOFError) as e:
        sys.stdout.flush()
        print(f"ERROR: {type(e).__name__}: {e}", file=sys.stderr)
        return 2
    ok = all(r[0] for r in results)
    if any(r[1] is False for r in results) and any(kgo_rt[k] is None or exe_rt[k] != kgo_rt[k] for k in RUNTIME_KEYS):
        print("\nHINT: a bitwise comparison failed and the recorded runtime environment (glibc, libgfortran, CPU) "
              "differs from the KGO's or the KGO has none: exact mode may not hold on a different runtime environment")
    if ok and package_diff and mode == "exact":
        bitwise = all(r[1] for r in results)
        print(f"\nMATCH: {'bitwise' if bitwise else 'within tolerance, NOT bitwise'} (package differs: {package_diff})")
    print("\nRESULT: " + ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

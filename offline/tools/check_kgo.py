#!/usr/bin/env python3
"""Check a built casim_column_driver against the committed KGO (Python 3 stdlib only).

Usage: check_kgo.py --exe EXE --out OUTDIR [--mode exact|tolerance|auto]
                    [--case NAME ...] [--cases-dir DIR] [--kgo-dir DIR]

For each case the tool extracts kgo/<case>/output.tar.xz into OUTDIR, verifies
MANIFEST.sha256, runs EXE on <cases-dir>/<case>.in and compares the output with
compare_outputs.py, one line per tolerance class. The KGO is only ever read.
EXE is not built here: see "Automated check" in offline/kgo/README.md.

--mode exact      same compiler and flags as the KGO build; every class must be
                  bitwise identical
--mode tolerance  same compiler, flags differing at most in the -O level
--mode auto       exact if the toolchains are identical, otherwise tolerance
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


def toolchain(path):
    """(compiler identity, sorted flags without -I/-J paths and -O level, -O levels) from a build record.

    The compiler identity includes the FC command: build_casim.sh takes extra flags (e.g. -march=native)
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
    return (r["driver_compiler"], r["compiler"], r["FC"]), tuple(sorted(flags)), tuple(levels)


def decide_mode(mode, exe_tc, kgo_tc):
    same_compiler, same_flags = exe_tc[0] == kgo_tc[0], exe_tc[1] == kgo_tc[1]
    identical = same_compiler and same_flags and exe_tc[2] == kgo_tc[2]
    if identical:
        what = "identical to the KGO toolchain"
    elif not same_compiler:
        what = (f"different compiler (exe: {exe_tc[0][0]}, FC={exe_tc[0][2]}; "
                f"KGO: {kgo_tc[0][0]}, FC={kgo_tc[0][2]})")
    elif not same_flags:
        what = "flags differ from the KGO build in more than the -O level"
    else:
        what = (f"same compiler and flags, -O level differs (exe {' '.join(sorted(set(exe_tc[2])))}; "
                f"KGO {' '.join(sorted(set(kgo_tc[2])))})")
    chosen = ("exact" if identical else "tolerance") if mode == "auto" else mode
    if chosen == "exact" and not identical:
        raise SetupError(f"exact mode needs the same compiler and flags as the KGO build: {what}")
    if chosen == "tolerance" and not (same_compiler and same_flags):
        raise SetupError(f"tolerance mode is only valid for the same compiler and flags apart from the -O level: {what}")
    return chosen, what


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


def check_case(case, args, mode, odir, out):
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
        if not passed:
            print("\n".join("    " + ln for ln in text.splitlines() if ln.strip()))
    expected = len(list(odir.iterdir())) - variant
    if total != expected:
        raise SetupError(f"{case}: the classes cover {total} files but the KGO holds {expected}")
    return ok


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
        mode, what = decide_mode(args.mode, exe_tc, kgo_tc)
        print(f"executable: {args.exe}\ntoolchain:  {what}\nmode:       {mode} (requested {args.mode})")
        exe_src = read_record(info, ("src_last_commit",))["src_last_commit"].split()[0]
        kgo_src = read_record(args.kgo_dir / cases[0] / "run_info.txt", ("src_last_commit",))["src_last_commit"].split()[0]
        if exe_src != kgo_src:
            print(f"NOTE: src was last changed in {exe_src} for this executable and in {kgo_src} for the KGO")
        out.mkdir(parents=True, exist_ok=True)
        refs = {c: extract_kgo(c, args.kgo_dir, out) for c in cases}
        print(f"KGO:        {len(cases)} case(s) extracted to {out} and verified against MANIFEST.sha256")
        ok = True
        for c in cases:
            print(f"\ncase {c}")
            ok &= check_case(c, args, mode, refs[c], out)
    except SetupError as e:
        sys.stdout.flush()
        print(f"ERROR: {e}", file=sys.stderr)
        return 2
    except (OSError, tarfile.TarError, lzma.LZMAError, EOFError) as e:
        sys.stdout.flush()
        print(f"ERROR: {type(e).__name__}: {e}", file=sys.stderr)
        return 2
    print("\nRESULT: " + ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

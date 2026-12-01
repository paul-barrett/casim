# Driver self-baseline (KGO) for the offline CASIM column driver

## Purpose

These directories hold the output of `casim_column_driver` at a known commit and
toolchain. They are a **regression anchor**: a way to see whether a later change
alters the driver's numbers. They are **not a scientific endorsement** and not a
validation against `casim-paulfield2024`. The baseline encodes current behaviour,
including known issues (R8 non-conservation paths, R9 stale locals, R15
out-of-bounds read in `activation.F90`). Never regenerate a KGO in place; a
changed baseline needs a recorded reason (plan section 4).

## What is baselined

| Item | Value |
|---|---|
| Cases | `cases/ref_idealised.in` (`kgo/ref_idealised/`), `cases/warm_cloud.in` (`kgo/warm_cloud/`), used exactly as written |
| Scheme | `option=22222` (double-moment), `aerosol_option=0`, `nxy_inner=1`, `parent_monc` |
| Build | gfortran, release, `-O2 -ffree-line-length-none -DDEF_MODEL=MODEL_MONC -DMODEL_MONC=4` (plan A3). No real promotion |
| `activate_in_cloud` | as written in each input: `ref_idealised` = 1 (default), `warm_cloud` = 2 (set in its `&overrides`) |
| casim-driver HEAD | `df6260e` (`df6260eb938767e8208c99423ea6197569393556`), branch `dev/driver-testing` |
| Last commit touching `src/` | `deab1a0` ("Casim hail diagnostic (#27)") |
| `src/` clean at build | yes (`git status --porcelain src` empty; recorded as `src_uncommitted: no`) |
| Driver source hashes (sha256, first 16) | `column_state_mod.F90` 8e38a5b27f57555b; `column_input_mod.F90` 8798d0b1277e73d8; `column_output_mod.F90` 1fc8200140eae461; `casim_column_driver.F90` efc53336d42a9885 |
| Library hash | `libcasim.a` ff7bf4b9d6e388c1 (a library hash is only comparable on the same toolchain) |
| Generated | 2026-11-25 |

The KGO files are in `fd70de6`. The baseline is the behaviour of the driver at `df6260e`.

Each `kgo/<case>/` holds:

| File | Content |
|---|---|
| `output.tar.xz` | the 117 output files of the `-O2` run (everything except `run_info.txt`; includes `input.in`), unpacked into `output/` |
| `MANIFEST.sha256` | sha256 of each of those 117 files, uncompressed, paths relative to `output/` |
| `input.in` | exact copy of the case file used |
| `run_info.txt` | the run record of the KGO run (evidence only; it holds the date, absolute paths, build record) |

Sizes: `ref_idealised` 12.5 MB uncompressed, 1.2 MB compressed; `warm_cloud` 0.53 MB uncompressed, 22.5 kB compressed.

## Toolchain (results can depend on all of these)

| Item | Value |
|---|---|
| Compiler | GNU Fortran (GCC) 11.5.0 20240719 (Red Hat 11.5.0-14) |
| glibc | 2.34 (`ldd --version`), glibc-2.34-284.el9_8.4 |
| libgfortran | 11.5.0-14.el9 |
| CPU | AMD EPYC 7763 64-Core Processor (x86_64) |
| OS | Red Hat Enterprise Linux 9.8 (Plow), kernel 5.14.0-687.66.1.el9_8 |

The check runner identifies the compiler by family and dotted version (`GNU Fortran 11.5.0`) plus `FC`; the
package suffix and build date (`(Red Hat 11.5.0-14)`, `20240719`) are informational. Newer build records
(`build_driver.sh`) also hold `driver_glibc`, `driver_libgfortran` and `driver_cpu`; the KGO records above
predate them and count as "not recorded". They are printed by `check_kgo.py` and never change its result.

## Commands

Run from the `casim-driver` repository root. `B` and `R` are directories outside the
repository (build and run output).

```bash
B=/path/to/builds; R=/path/to/runs; mkdir -p $R/bin
```

**Rebuild** (one build directory, release `-O2`):

```bash
./offline/build_casim.sh --clean --opt 2 src $B/kgo_O2
./offline/build_driver.sh $B/kgo_O2 $R/bin/casim_column_driver_O2
```

**Run** (run the executable by the path it was built at; `run_info.txt` finds the
build record through `argv[0]`):

```bash
for c in ref_idealised warm_cloud; do
  $R/bin/casim_column_driver_O2 offline/cases/$c.in $R/new_$c
done
```

**Check, exact** (same toolchain; expects identical files):

```bash
for c in ref_idealised warm_cloud; do
  X=$(mktemp -d); tar -xJf offline/kgo/$c/output.tar.xz -C $X
  (cd $X/output && sha256sum -c --quiet $OLDPWD/offline/kgo/$c/MANIFEST.sha256)   # KGO intact
  diff -r -x run_info.txt $X/output $R/new_$c && echo "$c: bitwise identical"
done
```

`python3 offline/tools/compare_outputs.py $X/output $R/new_$c` gives the same
verdict with per-file detail (exit 0 = identical values).

**Check, tolerance** (different flags or compiler; `NEW` = candidate output
directory, `REF` = extracted `output/`; the six commands cover all 117 files):

```bash
T=offline/tools/compare_outputs.py
python3 $T --files '^(qv|q1_ql|q2_qr|q6_qi|q7_qs|q8_qg)\.txt$' --rtol 1e-12 --atol 1e-15 NEW REF
python3 $T --files '^(q3_nl|q4_nr|q9_ni|q10_ns|q11_ng)\.txt$'  --rtol 1e-12 --atol 1e-6  NEW REF
python3 $T --files '^theta\.txt$'                              --rtol 1e-12              NEW REF
python3 $T --files '^(q5_m3r|q12_m3s|q13_m3g)\.txt$'                                      NEW REF
python3 $T --files '^(time|height|w|rho|pressure|exner)\.txt$'                            NEW REF
python3 $T --group diagnostic --exclude '^(time|height|w|rho|pressure|exner)\.txt$' --rtol 1e-6  --atol 1e-15 NEW REF
```

The last command also covers `input.in`, which is compared byte for byte.

**Regenerate the KGO** (only with a recorded reason; write to a new location first):

```bash
STAGE=$(mktemp -d) && cp -r $R/new_CASE $STAGE/output && rm $STAGE/output/run_info.txt
(cd $STAGE/output && sha256sum * > ../MANIFEST.sha256)
(cd $STAGE && tar --sort=name --mtime='2026-01-01 00:00Z' --owner=0 --group=0 --numeric-owner -cf - output | xz -9e -T1 > output.tar.xz)
```

## Automated check

`offline/tools/check_kgo.py` checks a built driver against this KGO in one command: it extracts
`output.tar.xz` under `--out`, verifies `MANIFEST.sha256`, runs the driver on both cases and prints one
line per tolerance class and `RESULT: PASS|FAIL` (exit 0 pass, 1 beyond tolerance, 2 setup error). It does
not build, and it never writes in the repository or the KGO.

```bash
./offline/build_casim.sh --clean --opt 2 src $B/kgo_O2
./offline/build_driver.sh $B/kgo_O2 $R/bin/casim_column_driver_O2
python3 offline/tools/check_kgo.py --exe $R/bin/casim_column_driver_O2 --out $R/check_O2                    # exact
python3 offline/tools/check_kgo.py --exe $R/bin/casim_column_driver_O3 --out $R/check_O3 --mode tolerance   # other -O level
```

- `--out` must be outside the repository and new for each run. `--case NAME` selects one case;
  `--cases-dir` and `--kgo-dir` point at other input or KGO directories.
- `--mode exact` needs the compiler identity (family and version, including `FC`) and flags of the KGO
  build, `-I`/`-J` paths aside, and every class bitwise identical. `tolerance` needs the same compiler and
  flags apart from the `-O` level. `auto` (default): identical toolchain, exact (not bitwise is a FAIL);
  same identity but another package string (for example `11.5.0-17` against `-14`), exact first and, if
  that is not bitwise, the tolerance classes on the same output. Any other compiler version or flag (debug,
  `-march=native`, another compiler) exits 2.
- A package-only difference prints a `NOTE:`. A pass then ends with `MATCH: bitwise (package differs: ...)`
  or `MATCH: within tolerance, NOT bitwise (package differs: ...)` before `RESULT: PASS`.
- The runtime keys of the build record are shown under the executable line (`not recorded` if absent).
  If a bitwise comparison fails and one differs from the KGO's, or the KGO has none, a `HINT:` says exact
  mode may not hold on another runtime environment. They never change the mode or the result.
- The classes and their tolerances are the table at the top of `check_kgo.py` (the six commands
  above). The `profile` files (`time`, `height`, `w`, `rho`, `pressure`, `exner`) must match exactly in every mode.
- If an input file differs from `kgo/<case>/input.in`, the tool prints a note and leaves `input.in` out of
  the comparison.

### Property check (no KGO needed)

```bash
python3 offline/tools/check_properties.py --exe $R/bin/casim_column_driver_O2 --out $R/prop_O2
```

`offline/tools/check_properties.py` runs the executable twice on each committed case and checks that the two
runs are byte-identical (all files except `run_info.txt`) and that `qv` and `q1` to `q13` are finite and
`>= 0` at every output time (`-0.0` counts as `>= 0`). No tolerance is involved; exit 0 pass, 1 fail, 2 setup
error. It works with any `-O` level but only for release builds: the debug build stops on `ref_idealised` as
written (R15). `--out` rules are as for `check_kgo.py`.

## Comparison policy

- **Exact:** same toolchain, same flags. Every one of the 117 files must be bitwise
  identical (`diff -r -x run_info.txt`). Use for refactors that must not change numbers.
- **Tolerance:** `|a-b| <= atol + rtol*|b|` per value, `b` being the KGO. Use for other
  flags, other compilers or intentional science changes.

### Measured spread (gfortran 11.5, same machine)

| Comparison | ref_idealised | warm_cloud |
|---|---|---|
| Same binary, run twice | bitwise identical | bitwise identical |
| `-O0` vs `-O2` | bitwise identical (all 117 files) | bitwise identical |
| debug (`-O0 -g -fcheck=all`, FPE traps; aic=2 override for ref) vs `-O2` | bitwise identical in all 116 data files | bitwise identical |
| `-O3` vs `-O2`, prognostics | 12 of 15 files differ; max \|a-b\|/max\|b\| 1.6e-15; theta 5.7e-14 K | 4 of 15 differ; max 1.1e-16 |
| `-O3` vs `-O2`, diagnostics | `dqc`, `dqr` only: 11 values, max 1.1e-19, all where the `-O2` value is 0 | none |

The `-O3` differences are rounding-level (a few ulp) but they also turn exact zeros into
tiny non-zero values: `q3_nl` by up to 1.9e-9 kg⁻¹, mass fields up to 1.1e-19 kg/kg,
and `dqc`/`dqr` by up to 1.1e-19. A pure `rtol` therefore fails; an `atol` floor is
needed, and it must depend on the unit class (mass about 1e-2 kg/kg at most, numbers
up to 1.5e8 kg⁻¹).

### Informational cross-compiler and FMA spread (not a baseline)

| Build (vs gfortran `-O2`) | ref_idealised | warm_cloud |
|---|---|---|
| gfortran `-O2 -march=native` (FMA) | prognostics 12 of 15 differ, max 2.1e-15 normalised; diagnostics 4 files, max 3.3e-16 | prognostics 4 of 15 differ, max 1.1e-16; diagnostics identical |
| pgfortran 18.7 `-O2` (scratch driver copy, see below) | prognostics 12 of 15 differ, max 2.8e-14 normalised (`q3_nl`); diagnostics 38 of 102 files differ, 1 beyond the diagnostic tolerance (`dth_total`, 5.7e-14 absolute) | prognostics 6 of 15 differ, **max 4.6e-5 normalised** (`q3_nl`, per value up to 4.6e-5; `q1_ql` 1.9e-6 per value); diagnostics 18 of 102 differ, up to 2.2e-5 normalised (`psedl`, `praut`, `nsedl`, `nraut`, `dbz_*`) |

For pgfortran in `warm_cloud` the differences stay at about 1e-15 until t=100 and then
jump to about 4.5e-5 (relative) in cloud number at levels 13-16; the initial state is
identical. The cause was not investigated (a threshold or branch in sedimentation or
autoconversion is a hypothesis). The gfortran FMA build does not show it, so it is not
simply FMA contraction. The pgfortran build also passes `ref_idealised` with the
prognostic tolerances below but fails `warm_cloud` (mass 2 files, number 2 files,
diagnostics 13 files).

Applying the proposed tolerances to pgfortran therefore fails. To cover this spread
the prognostics need roughly `rtol=1e-5` (mass) and `rtol=1e-4` (number); the
diagnostics still failed at `rtol=1e-4`, `atol=1e-12` in `warm_cloud` (small values
near zero), so a cross-compiler policy needs a different, field-scaled form. No
cross-compiler tolerance is proposed from two cases and one extra compiler.

### Proposed tolerances (need scientist agreement)

These values are **proposals only**. They are set from the spread of gfortran 11.5 on
one machine (`-O` levels), and the warm case has no ice. They need agreement from the
scientists (plan section 7, open questions). They are meant for same-compiler flag
changes and refactors, **not** for cross-compiler comparisons (see above).

| Group / class | rtol | atol | Measured need | Justification |
|---|---|---|---|---|
| Prognostic mass (`qv`, `q1_ql`, `q2_qr`, `q6_qi`, `q7_qs`, `q8_qg`) | 1e-12 | 1e-15 kg/kg | per-value relative ≤ 1.3e-15 where the value is well above the floor; zero-vs-tiny up to 1.1e-19 | rtol about 750x the observed rounding spread; atol 1e4x the zero-vs-tiny noise and 1e-13 of the field maximum |
| Prognostic number (`q3_nl`, `q4_nr`, `q9_ni`, `q10_ns`, `q11_ng`) | 1e-12 | 1e-6 kg⁻¹ | zero-vs-tiny up to 1.9e-9 | atol about 500x the noise and 7e-15 of the field maximum (1.5e8) |
| `theta` | 1e-12 | 0 | relative 1.7e-16 (never near zero) | as for mass, no floor needed |
| Third moments (`q5_m3r`, `q12_m3s`, `q13_m3g`) | 0 | 0 | all zero at 22222 | must stay exactly zero |
| Profile (`time`, `height`, `w`, `rho`, `pressure`, `exner`) | 0 | 0 | bitwise identical to the KGO in every build tried (`-O0`, `-O3`, debug, `-march=native`) | setup of the column, not microphysics output; must match exactly (confirmed 2026-11-27). `check_kgo.py` and the sixth command above use this class |
| Diagnostics (`casdiags`, single precision; all other files except the profile files) | 1e-6 | 1e-15 | no difference above 1.1e-19 absolute | single-precision values carry about 6e-8 relative rounding (ulp 1.2e-7 at worst); 1e-6 is about 8 ulp, so one flipped rounding bit after a double-precision change cannot fail. The atol floor is the same size as the mass floor |

Checks on the proposals (with `compare_outputs.py`): all `-O3`, `-O0` and debug runs of
both cases pass; a single value in `q2_qr` changed by +1e-9 (relative) is detected (exit 1)
and fails at `rtol=1e-10` (it passes at 1e-8). The tolerances are about three orders above the
rounding spread and about three orders below a 1e-9 relative change.

Not covered: a cross-compiler comparison. The pgfortran spread above exceeds these
tolerances in `warm_cloud`, so the tolerances are **not** valid for it. Any such
comparison should measure its own spread first.

## Known issues and gaps

- **R15:** with `activate_in_cloud=1` the debug build traps at `activation.F90:389`
  ("Index '2' of dimension 1 of array 'aerophys%n' above upper bound of 1"), exit 2.
  `ref_idealised.in` as written uses 1, so its debug run traps; the release `-O2` baseline
  runs and is unaffected at `aerosol_option=0`. The source fix (P5) is not approved.
  With `activate_in_cloud=2` the debug run completes with identical output.
- **Hail:** the three `hail_*` scalars are exactly 0 at every step in both cases, so the
  hail diagnostic is exercised (it runs) but not tested for meaningful values.
- **t=0 rows:** the diagnostics and scalars (`lwp`, `rwp`, ...) are zero at t=0 by REF
  convention, even for inputs with initial hydrometeors (`warm_cloud`).
- **Diagnostics are single precision** (`casdiags`); prognostics are double precision.
- **Coverage:** `warm_cloud` has no ice at all (9 of the 15 prognostic files are zero),
  so ice, snow and graupel processes are baselined only by `ref_idealised`.
- **R5:** `Rd`, `g`, `cp` in `mphys_constants` are stored at single precision (default
  real literals). A compile flag that promotes default reals would change the results.
  The baseline uses no such flag.
- **Not baselined:** option 11111 (`l_kfsm`) and every other option; aerosol
  (`aerosol_option>0`), `eulexp` sedimentation, 3-moment, `l_warm` (plan A1).
  `option=22220` crashes in CASIM (T2 report 5.3) and is rejected by the driver.
- **Compiler and libm dependence:** results can depend on compiler, flags, glibc and the
  CPU. Across gfortran `-O` levels and FMA the spread is rounding-level; pgfortran 18.7
  gives up to 4.6e-5 relative in `warm_cloud` (see above).
- **Other compilers (informational, not baselined):** pgfortran 18.7 compiles the CASIM
  library, but the committed driver does not compile or link with it: the keyword
  `exitstat=` in `column_output_mod.F90:69` is rejected ("PGF90-S-0079-Keyword form of
  argument illegal in this context for exitstat"), and even the positional form fails to
  link (`undefined reference to execute_command_line_`, the PGI 18.7 runtime lacks it).
  The informational results above use a scratch copy of the driver (outside the repos)
  in which the two `execute_command_line` calls (directory creation and the `input.in`
  copy) are replaced by the PGI `system` extension (`column_output_mod.F90:69`,
  `casim_column_driver.F90:253`); nothing else differs. nagfor 7.0 stops in
  `src/mphys_die.F90`, line 70: "Negative floating-point value raised to a real power"
  (the deliberate `(-1.)**0.5`, R4). ifort 19 is installed but its licence server is not
  reachable. No file in the repository was changed to work around these.
- **Build record:** `run_info.txt` finds `EXE.build_info.txt` through `argv[0]`;
  `src_uncommitted` is recorded when the driver is built, not when it runs.

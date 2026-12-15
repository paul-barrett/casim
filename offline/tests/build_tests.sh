#!/usr/bin/env bash
# Build (and optionally run) the Fortran test programs against a T1 build of
# the CASIM library.
#
# Usage: build_tests.sh [--run] BUILD_DIR OUT [SUBDIR ...]
#   --run      run every test executable after building; print its last line
#              of output; exit 1 if any test exits non-zero
#   BUILD_DIR  directory produced by build_casim.sh (libcasim.a, .mod files,
#              build_info.txt)
#   OUT        new directory outside the repository (refused if it exists or
#              is inside the repository)
#   SUBDIR     directory under offline/tests/ holding test_*.F90 (default:
#              unit). unit/test_utils.F90 is always compiled first.
#
# The compiler and flags are taken from BUILD_DIR/build_info.txt (FC: and
# flags: lines), as in build_driver.sh; only -J/-I are rewritten.
# Executables go to OUT/SUBDIR/, test_utils.o/.mod to OUT/obj/, and the build
# record to OUT/tests_build_info.txt. With --run, stdout and stderr of each
# test go to OUT/SUBDIR/NAME.out and NAME.err.
#
# Exit codes: 0 all good, 1 a test failed or did not compile, 2 usage or setup error.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

usage() { local fd=2; [[ "${1:-2}" -ne 0 ]] || fd=1; sed -n '2,/^set -euo/p' "${BASH_SOURCE[0]}" | sed '$d' | sed 's/^# \{0,1\}//' >&"$fd"; exit "${1:-2}"; }
die() { echo "ERROR: $*" >&2; exit 2; }

RUN=0
case "${1:-}" in
  --run) RUN=1; shift ;;
  -h|--help) usage 0 ;;
  -*) echo "Unknown option: $1" >&2; usage ;;
esac
[[ $# -ge 2 ]] || usage
BUILD_ARG="$1"; OUT_ARG="$2"; shift 2
SUBDIRS=("$@"); [[ ${#SUBDIRS[@]} -gt 0 ]] || SUBDIRS=(unit)

[[ -d "$BUILD_ARG" ]] || die "BUILD_DIR $BUILD_ARG does not exist"
BUILD="$(cd "$BUILD_ARG" && pwd)"
INFO="$BUILD/build_info.txt"
[[ -f "$INFO" && -f "$BUILD/libcasim.a" ]] || \
  die "$BUILD lacks build_info.txt or libcasim.a (run build_casim.sh first)"

REPO="$(git -C "$HERE" rev-parse --show-toplevel 2>/dev/null || true)"  # empty if tests/ is not in a repository
OUT="$(realpath -m "$OUT_ARG")"
[[ -z "$REPO" ]] || case "$OUT/" in "$REPO"/*) die "OUT $OUT is inside the repository $REPO" ;; esac
[[ ! -e "$OUT" ]] || die "OUT $OUT already exists"

for s in "${SUBDIRS[@]}"; do
  [[ "$s" =~ ^[A-Za-z0-9_]+$ && -d "$HERE/$s" ]] || die "unknown SUBDIR '$s' (not a directory under $HERE)"
done

FC="$(sed -n 's/^FC: *//p' "$INFO" | head -1)"
FLAGS_LINE="$(sed -n 's/^flags: *//p' "$INFO" | head -1)"
SRC="$(sed -n 's/^src_dir: *//p' "$INFO" | head -1)"
[[ -n "$FC" && -n "$FLAGS_LINE" ]] || die "cannot parse FC/flags from $INFO"

# Drop -J <dir> and -I <dir> from the recorded flags.
read -ra RAW <<< "$FLAGS_LINE"
FLAGS=()
i=0
while [[ $i -lt ${#RAW[@]} ]]; do
  case "${RAW[$i]}" in
    -J|-I) i=$((i+2)) ;;
    *) FLAGS+=("${RAW[$i]}"); i=$((i+1)) ;;
  esac
done

mkdir -p "$OUT/obj"
echo "Compiling unit/test_utils.F90"
"$FC" -c "${FLAGS[@]}" -I "$BUILD" -J "$OUT/obj" -o "$OUT/obj/test_utils.o" "$HERE/unit/test_utils.F90" \
  || { echo "ERROR: compiling test_utils.F90 failed" >&2; exit 1; }

EXES=()
for s in "${SUBDIRS[@]}"; do
  mkdir -p "$OUT/$s"
  found=0
  for f in "$HERE/$s"/test_*.F90; do
    [[ -e "$f" && "$(basename "$f")" != test_utils.F90 ]] || continue
    found=1
    name="$(basename "$f" .F90)"
    echo "Compiling $s/$name.F90"
    "$FC" "${FLAGS[@]}" -I "$BUILD" -I "$OUT/obj" -J "$OUT/obj" -o "$OUT/$s/$name" "$f" \
      "$OUT/obj/test_utils.o" "$BUILD/libcasim.a" || { echo "ERROR: compiling $s/$name.F90 failed" >&2; exit 1; }
    EXES+=("$OUT/$s/$name")
  done
  [[ $found -eq 1 ]] || die "no test_*.F90 in $HERE/$s"
done

{
  echo "tests_built:      $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo "compiler:         $("$FC" --version | head -1)"
  echo "flags:            ${FLAGS[*]} -I $BUILD"
  echo "library:          $BUILD/libcasim.a"
  echo "library_sha256:   $(sha256sum "$BUILD/libcasim.a" | cut -c1-16)"
  echo "subdirs:          ${SUBDIRS[*]}"
  if [[ -d "$SRC" ]]; then
    echo "src_git_head:     $(git -C "$SRC" rev-parse --short HEAD 2>/dev/null || echo unknown)"
    echo "src_last_commit:  $(git -C "$SRC" log -1 --format=%h -- . 2>/dev/null || echo unknown) (last commit touching src)"
    echo "src_uncommitted:  $([[ -z "$(git -C "$SRC" status --porcelain -- . 2>/dev/null)" ]] && echo no || echo YES)"
  fi
  echo "--- test sources (sha256) ---"
  for s in "${SUBDIRS[@]}"; do (cd "$HERE" && sha256sum unit/test_utils.F90 "$s"/test_*.F90 | cut -c1-16,65-); done | sort -u
} > "$OUT/tests_build_info.txt"

if [[ $RUN -eq 0 ]]; then
  echo "Built ${#EXES[@]} test(s) in $OUT (record: $OUT/tests_build_info.txt)"
  exit 0
fi

NFAIL=0
for exe in "${EXES[@]}"; do
  rc=0
  "$exe" > "$exe.out" 2> "$exe.err" || rc=$?
  echo "${exe#"$OUT"/}: exit $rc: $(tail -n 1 "$exe.out" 2>/dev/null || true)"
  if [[ $rc -ne 0 ]]; then
    NFAIL=$((NFAIL+1))
    grep '^FAIL' "$exe.out" | sed 's/^/    /' || true
    tail -n 5 "$exe.err" | sed 's/^/    stderr: /'
  fi
done
echo "Ran ${#EXES[@]} test(s): $NFAIL failed"
[[ $NFAIL -eq 0 ]] || exit 1

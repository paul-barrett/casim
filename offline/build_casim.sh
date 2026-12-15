#!/usr/bin/env bash
# Out-of-tree build of the CASIM library: SRC_DIR + offline/stubs -> BUILD_DIR.
# Nothing is written into SRC_DIR. Files are compiled in dependency order as
# computed by build_order.py (copied unchanged from casim-paulfield2024).
#
# Usage: build_casim.sh [--debug] [--opt LEVEL] [--clean] SRC_DIR BUILD_DIR
#   --debug      -O0 -g -fcheck=all -ffpe-trap=invalid,zero,overflow -fbacktrace
#   --opt LEVEL  optimisation level (default 2, i.e. -O2; default 0 with --debug)
#   --clean      remove BUILD_DIR contents first
# Environment: FC (default gfortran).
#
# Produces BUILD_DIR/libcasim.a, the .mod files, the .o files and
# BUILD_DIR/build_info.txt (compiler version, flags, build order).
# Exit codes: 0 success or help, 1 compile failure, 2 usage or setup error.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
FC=${FC:-gfortran}
OPT=""
DEBUG=0
CLEAN=0

usage() { local fd=2; [[ "${1:-2}" -ne 0 ]] || fd=1; sed -n '2,/^set -euo/p' "${BASH_SOURCE[0]}" | sed '$d' | sed 's/^# \{0,1\}//' >&"$fd"; exit "${1:-2}"; }

while [[ $# -gt 0 ]]; do
  case "$1" in
    --debug) DEBUG=1; shift ;;
    --opt)   [[ -n "${2:-}" ]] || usage; OPT="$2"; shift 2 ;;
    --clean) CLEAN=1; shift ;;
    -h|--help) usage 0 ;;
    --) shift; break ;;
    -*) echo "Unknown option: $1" >&2; usage ;;
    *) break ;;
  esac
done
[[ $# -eq 2 ]] || usage

SRC="$(cd "$1" && pwd)"
mkdir -p "$2"
BUILD="$(cd "$2" && pwd)"

if [[ "$BUILD" == "$SRC" || "$BUILD" == "$SRC"/* ]]; then
  echo "ERROR: BUILD_DIR must be outside SRC_DIR ($SRC)" >&2
  exit 2
fi

if [[ $CLEAN -eq 1 ]]; then
  find "$BUILD" -mindepth 1 -delete
fi

if [[ -z "$OPT" ]]; then
  if [[ $DEBUG -eq 1 ]]; then OPT=0; else OPT=2; fi
fi
FFLAGS=(-O"$OPT" -ffree-line-length-none -DDEF_MODEL=MODEL_MONC -DMODEL_MONC=4)
if [[ $DEBUG -eq 1 ]]; then
  FFLAGS+=(-g -fcheck=all -ffpe-trap=invalid,zero,overflow -fbacktrace)
fi
FFLAGS+=(-J "$BUILD" -I "$BUILD")

mapfile -t FILES < <(python3 "$HERE/build_order.py" "$HERE/stubs" "$SRC")

# Objects are written flat into BUILD_DIR, so basenames must be unique.
DUPS=$(printf '%s\n' "${FILES[@]}" | xargs -n1 basename | sort | uniq -d)
if [[ -n "$DUPS" ]]; then
  echo "ERROR: duplicate source file names: $DUPS" >&2
  exit 2
fi

{
  echo "date:     $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo "compiler: $("$FC" --version | head -1)"
  echo "FC:       $FC"
  echo "flags:    ${FFLAGS[*]}"
  echo "src_dir:  $SRC"
  echo "src_git:  $(git -C "$SRC" rev-parse --short HEAD 2>/dev/null || echo unknown)"
  echo "files:    ${#FILES[@]}"
  echo "build_order:"
  printf '  %s\n' "${FILES[@]}"
} > "$BUILD/build_info.txt"

OBJS=()
for f in "${FILES[@]}"; do
  obj="$BUILD/$(basename "${f%.*}").o"
  echo "Compiling $f"
  "$FC" -c "${FFLAGS[@]}" -o "$obj" "$f"
  OBJS+=("$obj")
done

rm -f "$BUILD/libcasim.a"
ar rcs "$BUILD/libcasim.a" "${OBJS[@]}"
echo "Done: $BUILD/libcasim.a (${#OBJS[@]} files); toolchain record in $BUILD/build_info.txt"

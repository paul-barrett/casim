#!/usr/bin/env bash
# Build the offline column driver against a T1 build of the CASIM library.
#
# Usage: build_driver.sh BUILD_DIR EXE
#   BUILD_DIR  directory produced by build_casim.sh (libcasim.a, .mod files,
#              build_info.txt)
#   EXE        output executable path
#              (its directory is created if it does not exist)
#
# The compiler and flags are taken from BUILD_DIR/build_info.txt (FC: and
# flags: lines), so the driver is compiled exactly like the library. Only the
# -J/-I options are rewritten: modules go to a temporary directory (so the
# driver's .mod files are not added to BUILD_DIR) and BUILD_DIR is on the
# include path.
#
# Also writes EXE.build_info.txt (toolchain, glibc, libgfortran and CPU of the
# build machine, library build record, source commit and whether SRC_DIR has
# uncommitted changes), which the driver copies into run_info.txt.
# Exit codes: 0 success or help, 1 compile failure, 2 usage or setup error.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DRV="$HERE/driver"

usage() { local fd=2; [[ "${1:-2}" -ne 0 ]] || fd=1; sed -n '2,/^set -euo/p' "${BASH_SOURCE[0]}" | sed '$d' | sed 's/^# \{0,1\}//' >&"$fd"; exit "${1:-2}"; }
case "${1:-}" in -h|--help) usage 0 ;; esac
[[ $# -eq 2 && "$1" != -* ]] || usage

BUILD="$(cd "$1" && pwd)"
mkdir -p "$(dirname "$2")"
EXE_DIR="$(cd "$(dirname "$2")" && pwd)"
EXE="$EXE_DIR/$(basename "$2")"
INFO="$BUILD/build_info.txt"
[[ -f "$INFO" && -f "$BUILD/libcasim.a" ]] || {
  echo "ERROR: $BUILD lacks build_info.txt or libcasim.a (run build_casim.sh first)" >&2; exit 2; }

FC="$(sed -n 's/^FC: *//p' "$INFO" | head -1)"
FLAGS_LINE="$(sed -n 's/^flags: *//p' "$INFO" | head -1)"
SRC="$(sed -n 's/^src_dir: *//p' "$INFO" | head -1)"
[[ -n "$FC" && -n "$FLAGS_LINE" ]] || { echo "ERROR: cannot parse FC/flags from $INFO" >&2; exit 2; }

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

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

# Runtime environment, recorded for information (results can depend on libm and the CPU).
glibc_version() {
  { ldd --version 2>&1 || true; } | sed -n '1p'
}
libgfortran_version() {
  local lib pkg
  lib="$("$FC" -print-file-name=libgfortran.so 2>/dev/null || true)"
  if [[ -z "$lib" || "$lib" == libgfortran.so ]]; then echo "not found by $FC"; return; fi
  lib="$(readlink -f "$lib" 2>/dev/null || echo "$lib")"
  pkg=""
  if command -v rpm >/dev/null 2>&1; then pkg="$(rpm -q libgfortran 2>/dev/null | paste -sd, - || true)"; fi
  if [[ -n "$pkg" && "$pkg" != *"not installed"* ]]; then echo "$lib (rpm $pkg)"; else echo "$lib"; fi
}
cpu_model() {
  local m=""
  if command -v lscpu >/dev/null 2>&1; then
    m="$(lscpu 2>/dev/null | sed -n '/^Model name:/{s/^Model name:[[:space:]]*//p;q;}' || true)"
  fi
  if [[ -z "$m" && -r /proc/cpuinfo ]]; then
    m="$(sed -n '/^model name/{s/^[^:]*:[[:space:]]*//p;q;}' /proc/cpuinfo || true)"
  fi
  echo "${m:-unknown}"
}

SOURCES=(column_state_mod.F90 column_input_mod.F90 column_output_mod.F90 casim_column_driver.F90)
OBJS=()
for f in "${SOURCES[@]}"; do
  echo "Compiling driver/$f"
  "$FC" -c "${FLAGS[@]}" -I "$BUILD" -J "$WORK" -o "$WORK/${f%.F90}.o" "$DRV/$f"
  OBJS+=("$WORK/${f%.F90}.o")
done
"$FC" "${FLAGS[@]}" -o "$EXE" "${OBJS[@]}" "$BUILD/libcasim.a"

{
  echo "driver_built:     $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo "driver_compiler:  $("$FC" --version | head -1)"
  echo "driver_flags:     ${FLAGS[*]} -I $BUILD"
  echo "driver_glibc:     $(glibc_version)"
  echo "driver_libgfortran: $(libgfortran_version)"
  echo "driver_cpu:       $(cpu_model)"
  echo "driver_sources:   (sha256)"
  for f in "${SOURCES[@]}"; do echo "  $(sha256sum "$DRV/$f" | cut -c1-16)  $f"; done
  echo "library:          $BUILD/libcasim.a"
  echo "library_sha256:   $(sha256sum "$BUILD/libcasim.a" | cut -c1-16)"
  if [[ -d "$SRC" ]]; then
    echo "src_dir:          $SRC"
    echo "src_git_head:     $(git -C "$SRC" rev-parse --short HEAD 2>/dev/null || echo unknown)"
    echo "src_last_commit:  $(git -C "$SRC" log -1 --format=%h -- . 2>/dev/null || echo unknown) (last commit touching src)"
    CHG="$(git -C "$SRC" status --porcelain -- . 2>/dev/null || echo unknown)"
    if [[ -z "$CHG" ]]; then echo "src_uncommitted:  no (git status --porcelain src is empty)"
    else echo "src_uncommitted:  YES"; echo "$CHG" | sed 's/^/    /'; fi
    NEWER="$(find "$SRC" -name '*.F90' -newer "$BUILD/libcasim.a" | head -5)"
    if [[ -z "$NEWER" ]]; then echo "src_newer_than_lib: no"
    else echo "src_newer_than_lib: YES (library may be stale)"; echo "$NEWER" | sed 's/^/    /'; fi
  fi
  echo "--- library build record ($INFO) ---"
  cat "$INFO"
} > "$EXE.build_info.txt"

echo "Done: $EXE (build record: $EXE.build_info.txt)"

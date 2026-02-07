#!/usr/bin/env bash
set -euo pipefail

# Build multiple VerifyPIN variants for RISC-V and produce per-variant ext2 disk images.
# Intended to be run inside the Singularity environment (where the RISC-V toolchain exists).
#
# Default variants: 2, 3, 5, 6, 7 (excluding 0, 1, 4 as requested).
#
# Outputs:
# - image/verifypin_<N>         (host-side staging file)
# - image/riscv_disk_pin_<N>    (ext2 disk image variant)



usage() {
  cat <<'EOF'
Usage:
  tooling/build_and_make_verifypin_disks.sh [options]

Options:
  --base <path>       Base ext2 disk image to clone (default: image/riscv_disk)
  --outdir <path>     Output directory for disk variants (default: image)
  --variants "..."    Space-separated variant numbers (default: "2 3 5 6 7")
  --riscv-cc <cc>     Cross-compiler command (default: auto-detect)
  --make-target <t>   Make target to build (default: riscv-auth)
  -h, --help          Show help
EOF
}

BASE="image/riscv_disk"
OUTDIR="image"
VARIANTS="0 1 2 3 4 5 6 7"
RISCV_CC=""
MAKE_TARGET="riscv-auth"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --base) BASE="$2"; shift 2;;
    --outdir) OUTDIR="$2"; shift 2;;
    --variants) VARIANTS="$2"; shift 2;;
    --riscv-cc) RISCV_CC="$2"; shift 2;;
    --make-target) MAKE_TARGET="$2"; shift 2;;
    -h|--help) usage; exit 0;;
    *) echo "Unknown arg: $1" >&2; usage; exit 2;;
  esac
done

# Resolve repo root
SCRIPT_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
REPO_ROOT=$(cd -- "${SCRIPT_DIR}/.." && pwd)
cd "$REPO_ROOT"

if [[ ! -f "$BASE" ]]; then
  echo "Base disk not found: $BASE" >&2
  exit 2
fi

command -v debugfs >/dev/null || {
  echo "debugfs not found (install e2fsprogs)." >&2
  exit 2
}

if [[ -z "$RISCV_CC" ]]; then
  if command -v riscv64-unknown-linux-gnu-gcc >/dev/null; then
    RISCV_CC="riscv64-unknown-linux-gnu-gcc"
  elif command -v riscv64-linux-gnu-gcc >/dev/null; then
    RISCV_CC="riscv64-linux-gnu-gcc"
  else
    echo "No RISC-V cross-compiler found." >&2
    exit 2
  fi
fi

verifypin_dir_for_variant() {
  case "$1" in
    0) echo "image/FISSC/Distribution-2.2/VerifyPIN/VerifyPIN_0";;
    1) echo "image/FISSC/Distribution-2.2/VerifyPIN/VerifyPIN_1_HB";;
    2) echo "image/FISSC/Distribution-2.2/VerifyPIN/VerifyPIN_2_HB+FTL";;
    3) echo "image/FISSC/Distribution-2.2/VerifyPIN/VerifyPIN_3_HB+FTL+INL";;
    4) echo "image/FISSC/Distribution-2.2/VerifyPIN/VerifyPIN_4_HB+FTL+INL+DPTC+PTCBK+LC";;
    5) echo "image/FISSC/Distribution-2.2/VerifyPIN/VerifyPIN_5_HB+FTL+DPTC+DC";;
    6) echo "image/FISSC/Distribution-2.2/VerifyPIN/VerifyPIN_6_HB+FTL+INL+DPTC+DT";;
    7) echo "image/FISSC/Distribution-2.2/VerifyPIN/VerifyPIN_7_HB+FTL+INL+DPTC+DT+SC";;
    *) echo "";;
  esac
}

check_rcS() {
  local disk="$1"
  echo "Sanity-checking /etc/rcS in $disk"

  debugfs -R "stat /etc/rcS" "$disk" >/dev/null 2>&1 \
    || { echo "ERROR: /etc/rcS missing"; exit 2; }

  local mode
  mode=$(debugfs -R "stat /etc/rcS" "$disk" | awk '/Mode:/{print $6}')
  [[ "$mode" == "0755" ]] \
    || { echo "ERROR: /etc/rcS wrong mode ($mode)"; exit 2; }

  local shebang
  shebang=$(debugfs -R "cat /etc/rcS" "$disk" | head -n 1)
  [[ "$shebang" =~ ^#! ]] \
    || { echo "ERROR: /etc/rcS missing shebang"; exit 2; }

  local interp=${shebang#\#!}
  interp=${interp%% *}
  debugfs -R "stat $interp" "$disk" >/dev/null 2>&1 \
    || { echo "ERROR: interpreter $interp missing"; exit 2; }

  echo "rcS OK"
}

mkdir -p "$OUTDIR"

disk_maker="tooling/make_verifypin_disk.sh"
[[ -f "$disk_maker" ]] || { echo "Missing $disk_maker"; exit 2; }

for v in $VARIANTS; do
  src_dir=$(verifypin_dir_for_variant "$v")
  [[ -n "$src_dir" && -d "$src_dir" ]] \
    || { echo "Invalid variant $v"; exit 2; }

  echo
  echo "=== Building VerifyPIN_$v ==="

  (cd "$src_dir" && make clean >/dev/null 2>&1 || true)
  (cd "$src_dir" && make "RISCV_CC=$RISCV_CC" "$MAKE_TARGET")

  built_bin="$src_dir/bin/verifypin_$v"
  [[ -f "$built_bin" ]] || { echo "Missing binary $built_bin"; exit 2; }

  stage_bin="$OUTDIR/verifypin_$v"
  cp -f "$built_bin" "$stage_bin"
  chmod 0755 "$stage_bin"

  out_disk="$OUTDIR/riscv_disk_pin_$v"
  echo "Creating disk: $out_disk"

  bash "$disk_maker" \
    --base "$BASE" \
    --binary "$stage_bin" \
    --out "$out_disk" \
    --version "$v"

  check_rcS "$out_disk"
done

echo
echo "All disk variants successfully built in $OUTDIR"


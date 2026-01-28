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

Example:
  tooling/build_and_make_verifypin_disks.sh \
    --base image/riscv_disk \
    --variants "2 3 5 6 7" \
    --make-target riscv-auth
EOF
}

BASE="image/riscv_disk"
OUTDIR="image"
VARIANTS="2 3 5 6 7"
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

# Resolve repo root based on this script location.
SCRIPT_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
REPO_ROOT=$(cd -- "${SCRIPT_DIR}/.." && pwd)
cd "$REPO_ROOT"

if [[ ! -f "$BASE" ]]; then
  echo "Base disk not found: $BASE" >&2
  exit 2
fi

command -v debugfs >/dev/null || {
  echo "debugfs not found (install e2fsprogs in this environment)." >&2
  exit 2
}

if [[ -z "$RISCV_CC" ]]; then
  if command -v riscv64-unknown-linux-gnu-gcc >/dev/null; then
    RISCV_CC="riscv64-unknown-linux-gnu-gcc"
  elif command -v riscv64-linux-gnu-gcc >/dev/null; then
    RISCV_CC="riscv64-linux-gnu-gcc"
  else
    echo "No RISC-V cross-compiler found (tried riscv64-unknown-linux-gnu-gcc and riscv64-linux-gnu-gcc)." >&2
    echo "Pass one explicitly with --riscv-cc <compiler>." >&2
    exit 2
  fi
fi

# Map variant number -> VerifyPIN directory.
verifypin_dir_for_variant() {
  case "$1" in
    2) echo "image/FISSC/Distribution-2.2/VerifyPIN/VerifyPIN_2_HB+FTL";;
    3) echo "image/FISSC/Distribution-2.2/VerifyPIN/VerifyPIN_3_HB+FTL+INL";;
    5) echo "image/FISSC/Distribution-2.2/VerifyPIN/VerifyPIN_5_HB+FTL+DPTC+DC";;
    6) echo "image/FISSC/Distribution-2.2/VerifyPIN/VerifyPIN_6_HB+FTL+INL+DPTC+DT";;
    7) echo "image/FISSC/Distribution-2.2/VerifyPIN/VerifyPIN_7_HB+FTL+INL+DPTC+DT+SC";;
    *)
      echo "";;
  esac
}

mkdir -p "$OUTDIR"

echo "Using:"
echo "- Base disk:   $BASE"
echo "- Out dir:    $OUTDIR"
echo "- Variants:   $VARIANTS"
echo "- RISCV_CC:   $RISCV_CC"
echo "- Make target:$MAKE_TARGET"

disk_maker="tooling/make_verifypin_disk.sh"
if [[ ! -x "$disk_maker" ]]; then
  # Allow running even if executable bit is not set.
  if [[ ! -f "$disk_maker" ]]; then
    echo "Disk-maker script not found: $disk_maker" >&2
    exit 2
  fi
fi

for v in $VARIANTS; do
  src_dir=$(verifypin_dir_for_variant "$v")
  if [[ -z "$src_dir" ]]; then
    echo "Skipping unknown variant: $v" >&2
    continue
  fi
  if [[ ! -d "$src_dir" ]]; then
    echo "Variant source directory not found: $src_dir" >&2
    exit 2
  fi

  echo
  echo "=== Building VerifyPIN_${v} (from $src_dir) ==="
  (cd "$src_dir" && make clean >/dev/null 2>&1 || true)
  (cd "$src_dir" && make "RISCV_CC=$RISCV_CC" "$MAKE_TARGET")

  built_bin="$src_dir/bin/verifypin_${v}"
  if [[ ! -f "$built_bin" ]]; then
    echo "Expected binary not found: $built_bin" >&2
    exit 2
  fi

  stage_bin="$OUTDIR/verifypin_${v}"
  cp -f "$built_bin" "$stage_bin"
  chmod 0755 "$stage_bin" || true
  echo "Staged: $stage_bin"

  out_disk="$OUTDIR/riscv_disk_pin_${v}"
  echo "Creating disk: $out_disk"
  bash "$disk_maker" --base "$BASE" --binary "$stage_bin" --out "$out_disk" --version "$v"

done

echo
echo "All requested disk variants are ready under: $OUTDIR"

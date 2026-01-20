#!/usr/bin/env bash
set -euo pipefail

usage() {
  cat <<'EOF'
Create a gem5 RISC-V root disk image variant for a given VerifyPIN binary.

This script avoids mounting (no sudo) by using debugfs to edit the ext2 image.

Usage:
  tooling/make_verifypin_disk.sh \
    --base image/riscv_disk \
    --binary image/verifypin_1 \
    --out image/riscv_disk_pin_1 \
    --version 1

Notes:
- The output image is copied from --base, then the binary is installed at:
    /root/usr/local/bin/verifypin_<version>
- The init script /etc/init.d/S90verifypin is replaced to run that binary and
  exit via /sbin/m5.
EOF
}

BASE=""
BIN=""
OUT=""
VERSION=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --base) BASE="$2"; shift 2;;
    --binary) BIN="$2"; shift 2;;
    --out) OUT="$2"; shift 2;;
    --version) VERSION="$2"; shift 2;;
    -h|--help) usage; exit 0;;
    *) echo "Unknown arg: $1" >&2; usage; exit 2;;
  esac
done

if [[ -z "$BASE" || -z "$BIN" || -z "$OUT" || -z "$VERSION" ]]; then
  echo "Missing required args." >&2
  usage
  exit 2
fi

if [[ ! -f "$BASE" ]]; then
  echo "Base image not found: $BASE" >&2
  exit 2
fi
if [[ ! -f "$BIN" ]]; then
  echo "Binary not found: $BIN" >&2
  exit 2
fi

command -v debugfs >/dev/null || { echo "debugfs not found (install e2fsprogs)" >&2; exit 2; }

mkdir -p "$(dirname "$OUT")"

# Copy base -> out (reflink if available)
cp --reflink=auto --sparse=auto "$BASE" "$OUT"

# Sanity check: output should be an ext2/3/4 image file.
if ! file "$OUT" | grep -qiE 'ext[234] filesystem'; then
  echo "Output image does not look like an ext filesystem: $OUT" >&2
  file "$OUT" >&2 || true
  exit 2
fi

REMOTE_BIN_DIR="/root/usr/local/bin"
REMOTE_BIN="$REMOTE_BIN_DIR/verifypin_${VERSION}"

# Ensure target dir exists (it should in your base image; mkdir is harmless if it does).
debugfs -w -R "mkdir -p $REMOTE_BIN_DIR" "$OUT" >/dev/null 2>&1 || true

# Remove any previous versions we might be overwriting.
# Ignore failures if files don't exist.
for old in "$REMOTE_BIN_DIR"/verifypin_*; do
  # This glob is on the host; we want to rm by common names.
  :
done
for name in verifypin_0 verifypin_1 verifypin_2 verifypin_3 verifypin_4 verifypin_5 verifypin_6 verifypin_7 verifypin_8 verifypin_9; do
  debugfs -w -R "rm $REMOTE_BIN_DIR/$name" "$OUT" >/dev/null 2>&1 || true
done

# Install the new binary.
debugfs -w -R "write $BIN $REMOTE_BIN" "$OUT" >/dev/null

# Ensure it is executable (0755).
BIN_INODE=$(debugfs -R "stat $REMOTE_BIN" "$OUT" 2>/dev/null | awk '/Inode:/{print $2; exit}')
if [[ -z "$BIN_INODE" ]]; then
  echo "Failed to locate inode for $REMOTE_BIN inside $OUT" >&2
  exit 2
fi
debugfs -w -R "set_inode_field $BIN_INODE mode 0100755" "$OUT" >/dev/null

# Create init script to run the chosen binary and exit via m5.
TMP_INIT=$(mktemp)
trap 'rm -f "$TMP_INIT"' EXIT
cat >"$TMP_INIT" <<EOF
#!/bin/sh
echo "[guest] Starting VerifyPin${VERSION} timing run..."

/sbin/m5 resetstats

$REMOTE_BIN
ret=\$?

/sbin/m5 dumpstats
/sbin/m5 exit
EOF

# Replace init script inside the image.
debugfs -w -R "rm /etc/init.d/S90verifypin" "$OUT" >/dev/null 2>&1 || true
debugfs -w -R "write $TMP_INIT /etc/init.d/S90verifypin" "$OUT" >/dev/null

INIT_INODE=$(debugfs -R "stat /etc/init.d/S90verifypin" "$OUT" 2>/dev/null | awk '/Inode:/{print $2; exit}')
debugfs -w -R "set_inode_field $INIT_INODE mode 0100755" "$OUT" >/dev/null

echo "Wrote $OUT"
echo "- Installed: $REMOTE_BIN"
echo "- Init: /etc/init.d/S90verifypin"

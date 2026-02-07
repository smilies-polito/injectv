#!/usr/bin/env bash
set -euo pipefail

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
    -h|--help) exit 0;;
    *) echo "Unknown arg: $1" >&2; exit 2;;
  esac
done

if [[ -z "$BASE" || -z "$BIN" || -z "$OUT" || -z "$VERSION" ]]; then
  echo "Missing required args." >&2
  exit 2
fi

command -v debugfs >/dev/null || {
  echo "debugfs not found" >&2
  exit 2
}

cp --reflink=auto --sparse=auto "$BASE" "$OUT"

REMOTE_BIN_DIR="/root/usr/local/bin"
REMOTE_BIN_PATH="$REMOTE_BIN_DIR/verifypin_${VERSION}"

### ------------------------------------------------------------------
### Install VerifyPIN binary
### ------------------------------------------------------------------

debugfs -w -R "mkdir -p $REMOTE_BIN_DIR" "$OUT" >/dev/null 2>&1 || true

# Clean up older versions
for i in {0..9}; do
  debugfs -w -R "rm $REMOTE_BIN_DIR/verifypin_$i" "$OUT" >/dev/null 2>&1 || true
done

debugfs -w -R "write $BIN $REMOTE_BIN_PATH" "$OUT" >/dev/null

BIN_INODE=$(debugfs -R "stat $REMOTE_BIN_PATH" "$OUT" | awk '/Inode:/{print $2; exit}')
debugfs -w -R "set_inode_field $BIN_INODE mode 0100755" "$OUT" >/dev/null

### ------------------------------------------------------------------
### Create rcS CONTENT
### ------------------------------------------------------------------

TMP_RCS=$(mktemp)
trap 'rm -f "$TMP_RCS"' EXIT

cat >"$TMP_RCS" <<EOF
#!/bin/sh
# /etc/rcS
export PATH=/sbin:/bin:/usr/sbin:/usr/bin
mount -t tmpfs  tmpfs  /tmp -o noexec,nosuid,nodev
mount -t sysfs  sysfs  /sys
mount -t proc   proc   /proc
mkdir -p /dev/pts
mount -t devpts devpts /dev/pts
mkdir -p /dev/shm
mount -t tmpfs  tmpfs  /dev/shm
mount -o noatime -t tmpfs tmpfs /mnt
mkdir -p /mnt/nfs
hostname UCanLinux
dmesg -n 1
echo 0 > /proc/sys/kernel/printk 2>/dev/null || true
sleep 2
echo "[guest] Running m5 exit now..."
/sbin/m5 exit >/dev/ttyS0 2>&1 || true
echo "[guest] Restored. Running VerifyPIN ($VERSION)..."
$REMOTE_BIN_PATH
/sbin/m5 exit 0
EOF

### ------------------------------------------------------------------
### Install Binary and rcS
### ------------------------------------------------------------------

# 1. First, create the directories and write the files
# We do this to ensure inodes are allocated
INIT_CMDS=$(mktemp)
trap 'rm -f "$INIT_CMDS" "$TMP_RCS"' EXIT

cat >"$INIT_CMDS" <<EOF
mkdir -p $REMOTE_BIN_DIR
rm $REMOTE_BIN_PATH
write $BIN $REMOTE_BIN_PATH
mkdir -p /etc
rm /etc/rcS
write $TMP_RCS /etc/rcS
EOF

debugfs -w -f "$INIT_CMDS" "$OUT" >/dev/null 2>&1

# 2. Discovery: Get the exact Inodes now that they exist
BIN_INODE=$(debugfs -R "stat $REMOTE_BIN_PATH" "$OUT" 2>/dev/null | awk '/Inode:/{print $2; exit}')
RCS_INODE=$(debugfs -R "stat /etc/rcS" "$OUT" 2>/dev/null | awk '/Inode:/{print $2; exit}')

if [[ -z "$BIN_INODE" || -z "$RCS_INODE" ]]; then
    echo "FATAL: Could not find inodes for binary or rcS" >&2
    exit 1
fi

# 3. Application: Set permissions using the explicit Inodes
# We use the numeric Inode directly to avoid "File not found by ext2_lookup"
PERM_CMDS=$(mktemp)
trap 'rm -f "$INIT_CMDS" "$PERM_CMDS" "$TMP_RCS"' EXIT

cat >"$PERM_CMDS" <<EOF
set_inode_field <$BIN_INODE> mode 0100755
set_inode_field <$RCS_INODE> mode 0100755
EOF

debugfs -w -f "$PERM_CMDS" "$OUT" >/dev/null 2>&1

# Force flush to disk
sync "$OUT"

### ------------------------------------------------------------------
### FINAL VALIDATION
### ------------------------------------------------------------------

echo "--- VALIDATION ---"

# Verify Content
ACTUAL_CONTENT=$(debugfs -R "cat /etc/rcS" "$OUT" 2>/dev/null | grep "$REMOTE_BIN_PATH")
if [[ -n "$ACTUAL_CONTENT" ]]; then
    echo "[PASS] /etc/rcS correctly points to $REMOTE_BIN_PATH"
else
    echo "[FAIL] /etc/rcS content mismatch!" >&2
    exit 1
fi

# Verify Mode - Using sed to be more robust than awk
FINAL_MODE=$(debugfs -R "stat /etc/rcS" "$OUT" 2>/dev/null | sed -n 's/.*Mode:[[:space:]]*\([0-9]\+\).*/\1/p')

# debugfs output can be '0755' or '755'
if [[ "$FINAL_MODE" == "0755" || "$FINAL_MODE" == "755" ]]; then
    echo "[PASS] /etc/rcS mode is 0755"
else
    echo "[FAIL] /etc/rcS mode is $FINAL_MODE (Expected 0755)" >&2
    exit 1
fi

echo "Successfully wrote $OUT"

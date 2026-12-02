#!/bin/bash
# run-qemu.sh — build the schedprobe QNX 8.0 image and boot it in QEMU.
# Needs: QNX SDP 8.0 installed via QNX Everywhere (see README.md),
# qemu-system-x86_64 on the host, and an SSH key at ~/.ssh/id_ed25519.pub.
set -euo pipefail

if [ -z "${QNX_HOST:-}" ]; then
    if [ -f "$HOME/qnx800/qnxsdp-env.sh" ]; then
        # shellcheck disable=SC1091
        source "$HOME/qnx800/qnxsdp-env.sh"
    else
        echo "QNX SDP 8.0 not found. Install it first (see README.md)," >&2
        echo "then re-run this script." >&2
        exit 1
    fi
fi

# 1. Cross-compile the probe for QNX 8.0 x86_64.
cmake -B build -DCMAKE_TOOLCHAIN_FILE=qnx-toolchain.cmake
cmake --build build

# 2. Build a bootable QEMU image containing the probe.
mkdir -p qnxvm
cp build/schedprobe qnxvm/
cp schedprobe.build qnxvm/
cd qnxvm
mkqnximage --type=qemu --arch=x86_64 \
    --ssh-ident="$HOME/.ssh/id_ed25519.pub" --build

# 3. Boot it headless; guest SSH is forwarded to host port 2222.
qemu-system-x86_64 -smp 2 --cpu max -m 1G \
    -drive file=output/disk-qemu.vmdk,if=ide,id=drv0 \
    -netdev user,id=net0,hostfwd=tcp::2222-:22 \
    -device e1000,netdev=net0 -display none -daemonize

echo "QNX 8.0 is booting in QEMU. When it answers, run the probe:"
echo "  ssh -p 2222 root@localhost '/proc/boot/schedprobe -csv > /tmp/measured.csv'"
echo "  scp -P 2222 root@localhost:/tmp/measured.csv ."
echo "  schedlab compare threads.yaml measured.csv"

"""
Boot Linux with Atomic CPU, checkpoint after boot (in-guest `m5 exit`),
restore with Timing CPU, and let the init.d script run VerifyPIN automatically.
"""

from gem5.components.boards.riscv_board import RiscvBoard
from gem5.components.cachehierarchies.classic.private_l1_private_l2_walk_cache_hierarchy import \
    PrivateL1PrivateL2WalkCacheHierarchy
from gem5.components.memory import SingleChannelDDR3_1600
from gem5.components.processors.cpu_types import CPUTypes
from gem5.components.processors.simple_processor import SimpleProcessor
from gem5.isas import ISA
from gem5.simulate.simulator import Simulator
from gem5.resources.resource import DiskImageResource, BootloaderResource, KernelResource
from gem5.utils.requires import requires

import m5
import os
import sys

# Ensure the correct ISA is used
requires(isa_required=ISA.RISCV)

# Paths — adjust to your local paths
OPENSBI = "/home/develop/Documents/THESIS/injectv/image/opensbi/build/platform/generic/firmware/fw_jump.elf"
DISKIMG = "/home/develop/Documents/THESIS/injectv/image/riscv_disk"
KERNEL  = "/home/develop/Documents/THESIS/injectv/image/linux/vmlinux"

CHECKPOINT_DIR = "checkpoint_after_boot"

# In-guest script delivered via m5 "readfile"
RUNSCRIPT = r"""#!/bin/sh
echo "[guest] Linux booted. Triggering first m5 exit for checkpoint..."
/sbin/m5 exit

echo "[guest] Restored. Letting init.d scripts run VerifyPIN..."
# The init.d script will automatically execute /usr/local/bin/verifypin_0
# and trigger /sbin/m5 exit at the end
"""

def make_board(cpu_type: CPUTypes) -> RiscvBoard:
    cache = PrivateL1PrivateL2WalkCacheHierarchy(
        l1d_size="32KiB", l1i_size="32KiB", l2_size="512KiB"
    )
    memory = SingleChannelDDR3_1600()
    processor = SimpleProcessor(cpu_type=cpu_type, isa=ISA.RISCV, num_cores=1)

    board = RiscvBoard(
        clk_freq="1GHz",
        processor=processor,
        memory=memory,
        cache_hierarchy=cache,
    )

    board.set_kernel_disk_workload(
        bootloader=BootloaderResource(local_path=OPENSBI),
        disk_image=DiskImageResource(DISKIMG),
        kernel=KernelResource(local_path=KERNEL),
        readfile_contents=RUNSCRIPT,  # delivered inside guest as m5 "readfile"
    )
    return board

def main():
    # --- Phase 1: Boot with ATOMIC and stop on first m5 exit ---
    print("gem5 starting with ATOMIC CPU. Linux is booting...")
    atomic_board = make_board(CPUTypes.ATOMIC)
    sim1 = Simulator(board=atomic_board)

    print("Waiting for first in-guest m5 exit (checkpoint trigger)...")
    ev1 = sim1.run()
    #print(f"Exit cause: {ev1.getCause()}")
    print(f"Tick at first exit (end of boot, atomic): {m5.curTick()}")

    #if ev1.getCause() != "m5_exit instruction encountered":
    #    print("Unexpected exit before checkpoint — aborting.")
    #    sys.exit(1)

    print("Saving checkpoint...")
    if not os.path.exists(CHECKPOINT_DIR):
        os.makedirs(CHECKPOINT_DIR)
    sim1.save_checkpoint(CHECKPOINT_DIR)
    print(f"Checkpoint saved at: {CHECKPOINT_DIR}")

    # --- Phase 2: Switch to TIMING, restore, let init.d run VerifyPIN ---
    print("Restoring with TIMING CPU and continuing...")
    timing_board = make_board(CPUTypes.TIMING)
    sim2 = Simulator(board=timing_board, checkpoint_path=CHECKPOINT_DIR)

    print(f"Tick before init.d runs VerifyPIN (restored, timing): {m5.curTick()}")

    ev2 = sim2.run()
    #print(f"Exit cause: {ev2.getCause()}")

    print(f"Tick after VerifyPIN finished (post-exec, timing): {m5.curTick()}")

    print("Done.")


main()


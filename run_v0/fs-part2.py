# restore_and_run.py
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

import m5, os

requires(isa_required=ISA.RISCV)

# Paths
OPENSBI = "/home/develop/Documents/THESIS/injectv/image/opensbi/build/platform/generic/firmware/fw_jump.elf"
DISKIMG = "/home/develop/Documents/THESIS/injectv/image/riscv_disk"
KERNEL  = "/home/develop/Documents/THESIS/injectv/image/linux/vmlinux"
CHECKPOINT_DIR = "checkpoint_after_boot"

# Script that runs VerifyPin and then stops
RUNSCRIPT = r"""#!/bin/sh
echo "[guest] Starting VerifyPin..."
/home/root/VerifyPin > /home/root/verifypin_output.txt
echo "[guest] VerifyPin finished. Triggering m5 exit..."
/sbin/m5 exit
"""

def make_board(cpu_type: CPUTypes):
    cache = PrivateL1PrivateL2WalkCacheHierarchy("32KiB", "32KiB", "512KiB")
    memory = SingleChannelDDR3_1600()
    proc = SimpleProcessor(cpu_type=cpu_type, isa=ISA.RISCV, num_cores=1)

    board = RiscvBoard("1GHz", proc, memory, cache)
    board.set_kernel_disk_workload(
        bootloader=BootloaderResource(local_path=OPENSBI),
        disk_image=DiskImageResource(DISKIMG),
        kernel=KernelResource(local_path=KERNEL),
        readfile_contents=RUNSCRIPT,
    )
    return board

def main():
    print("Restoring checkpoint with TIMING CPU...")
    board = make_board(CPUTypes.TIMING)

    sim = Simulator(board=board, checkpoint_path=CHECKPOINT_DIR)
    exit_event = sim.run()

    print(f"Simulation exited at tick={m5.curTick()}")

    # After sim stops, pull VerifyPin result from guest's output
    # (assumes the disk image is persistent and we redirected output)
    out_file = "/home/develop/Documents/THESIS/injectv/image/riscv_disk/verifypin_output.txt"
    if os.path.exists(out_file):
        with open(out_file, "r") as f:
            print("===== VerifyPin Output =====")
            print(f.read())
            print("============================")
    else:
        print("Warning: VerifyPin output file not found in host disk image")

main()


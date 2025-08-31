# boot_and_ckpt.py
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

OPENSBI = "/home/develop/Documents/THESIS/injectv/image/opensbi/build/platform/generic/firmware/fw_jump.elf"
DISKIMG = "/home/develop/Documents/THESIS/injectv/image/riscv_disk"
KERNEL  = "/home/develop/Documents/THESIS/injectv/image/linux/vmlinux"
CHECKPOINT_DIR = "checkpoint_after_boot"

RUNSCRIPT = r"""#!/bin/sh
echo "[guest] Linux booted. Triggering first m5 exit for checkpoint..."
/sbin/m5 exit
"""
#TODO fix readfile invocation in normal run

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
    print("Booting Linux with ATOMIC CPU...")
    board = make_board(CPUTypes.ATOMIC)
    sim = Simulator(board=board)
    ev = sim.run()
    print(f"Exited at tick={m5.curTick()} (for checkpoint)")

    if not os.path.exists(CHECKPOINT_DIR):
        os.makedirs(CHECKPOINT_DIR)
    sim.save_checkpoint(CHECKPOINT_DIR)
    print(f"Checkpoint saved at {CHECKPOINT_DIR}")


main()


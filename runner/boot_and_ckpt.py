#!/usr/bin/env python3
# boot_and_ckpt.py
"""
Run gem5 to boot the disk image and save a checkpoint.
Usage example:
  ./build/RISCV/gem5.opt boot_and_ckpt.py \
    --opensbi /path/fw_jump.elf \
    --disk /path/root_disk.img \
    --kernel /path/vmlinux \
    --checkpoint-dir checkpoint_after_boot \
    --outdir m5out_boot \
    --cpu ATOMIC
"""
import argparse
import os
import m5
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

requires(isa_required=ISA.RISCV)

def make_board(cpu_type: CPUTypes, kernel, diskimg, opensbi):
    cache = PrivateL1PrivateL2WalkCacheHierarchy("32KiB", "32KiB", "512KiB")
    memory = SingleChannelDDR3_1600()
    proc = SimpleProcessor(cpu_type=cpu_type, isa=ISA.RISCV, num_cores=1)

    board = RiscvBoard("1GHz", proc, memory, cache)
    board.set_kernel_disk_workload(
        bootloader=BootloaderResource(local_path=opensbi),
        disk_image=DiskImageResource(diskimg),
        kernel=KernelResource(local_path=kernel),
        )
    return board

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--opensbi", required=True, help="Path to opensbi fw_jump.elf")
    parser.add_argument("--disk", required=True, help="Path to disk image")
    parser.add_argument("--kernel", required=True, help="Path to kernel vmlinux")
    parser.add_argument("--checkpoint-dir", default="checkpoint_after_boot")
    parser.add_argument("--outdir", default="m5out_boot", help="m5out directory")
    parser.add_argument("--cpu", default="ATOMIC", choices=["ATOMIC", "TIMING"], help="CPU type for the boot run (default ATOMIC)")
    args = parser.parse_args()

    #m5.options.outdir = args.outdir

    cpu_type = CPUTypes.ATOMIC if args.cpu.upper() == "ATOMIC" else CPUTypes.TIMING

    # set gem5 outdir via environment (gem5 also supports --outdir arg)
    print("Booting Linux to create checkpoint...")
    board = make_board(cpu_type, kernel=args.kernel, diskimg=args.disk, opensbi=args.opensbi)
    sim = Simulator(board=board)
    ev = sim.run()
    print(f"Exited at tick={m5.curTick()} (for checkpoint)")

    if not os.path.exists(args.checkpoint_dir):
        os.makedirs(args.checkpoint_dir)
    sim.save_checkpoint(args.checkpoint_dir)
    print(f"Checkpoint saved at {args.checkpoint_dir}")
    print(f"m5out directory (should contain logs): {args.outdir}")

main()


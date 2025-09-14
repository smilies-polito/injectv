#!/usr/bin/env python3
# restore_and_run.py
"""
Restore checkpoint and run with optional FaultInjector parameters.
Usage example:
  ./build/RISCV/gem5.opt restore_and_run.py \
    --checkpoint-dir checkpoint_after_boot \
    --opensbi /path/fw_jump.elf \
    --disk /path/root_disk.img \
    --kernel /path/vmlinux \
    --outdir m5out_run1 \
    --cpu TIMING \
    --no-fault
or with faults:
  ./build/RISCV/gem5.opt restore_and_run.py ... \
    --num-faults 3 --first-delay 100 --tick-start 641522475000 --delay 5000 --num-bits 2 --seed 1234
"""
import argparse
import os
import m5
from gem5.components.boards.riscv_board import RiscvBoard
from gem5.components.cachehierarchies.classic.private_l1_private_l2_walk_cache_hierarchy import (
    PrivateL1PrivateL2WalkCacheHierarchy,
)
from gem5.components.memory import SingleChannelDDR3_1600
from gem5.components.processors.cpu_types import CPUTypes
from gem5.components.processors.simple_processor import SimpleProcessor
from gem5.isas import ISA
from gem5.simulate.simulator import Simulator
from gem5.resources.resource import DiskImageResource, BootloaderResource, KernelResource
from gem5.utils.requires import requires

from m5.objects import FaultInjector
from m5.objects import *

requires(isa_required=ISA.RISCV)

def make_board(cpu_type: CPUTypes, kernel, diskimg, opensbi):
    cache = PrivateL1PrivateL2WalkCacheHierarchy(l1d_size="32KiB",
                                                 l1i_size="32KiB",
                                                 l2_size="512KiB")
    memory = SingleChannelDDR3_1600()
    proc = SimpleProcessor(cpu_type=cpu_type, isa=ISA.RISCV, num_cores=1)

    board = RiscvBoard(
        clk_freq="1GHz",
        processor=proc,
        memory=memory,
        cache_hierarchy=cache,
    )

    board.set_kernel_disk_workload(
        bootloader=BootloaderResource(local_path=opensbi),
        disk_image=DiskImageResource(diskimg),
        kernel=KernelResource(local_path=kernel),
    )
    return board

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--checkpoint-dir", required=True)
    parser.add_argument("--opensbi", required=True)
    parser.add_argument("--disk", required=True)
    parser.add_argument("--kernel", required=True)
    parser.add_argument("--outdir", default="m5out", help="m5out directory for this run")
    parser.add_argument("--cpu", default="TIMING", choices=["TIMING", "ATOMIC"])
    # Fault params (optional)
    parser.add_argument("--mode", type=int, default=0, help="Mode for FAULTER (0=random,1=precise etc.)")
    parser.add_argument("--num-faults", type=int, default=0)
    parser.add_argument("--first-delay", type=int, default=0)
    parser.add_argument("--tick-start", type=int, default=0)
    parser.add_argument("--delay", type=int, default=0)
    parser.add_argument("--reg-target", type=str, default="")
    parser.add_argument("--bit-index", type=int, default=0)
    parser.add_argument("--num-bits", type=int, default=0)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--no-fault", action="store_true", help="Run without attaching FaultInjector")
    args = parser.parse_args()

    cpu_type = CPUTypes.TIMING if args.cpu.upper() == "TIMING" else CPUTypes.ATOMIC

    print("Restoring checkpoint...")
    board = make_board(cpu_type, kernel=args.kernel, diskimg=args.disk, opensbi=args.opensbi)

    sim = Simulator(board=board, checkpoint_path=args.checkpoint_dir)
    print(f"[python] restored tick before creating injector: {m5.curTick()}")

    cpu_core = board.get_processor().get_cores()[0].get_simobject()

    if (not args.no_fault) and args.num_faults > 0:
        print("Creating FaultInjector with params:", {
            "mode": args.mode,
            "num_faults": args.num_faults,
            "first_delay": args.first_delay,
            "tick_start": args.tick_start,
            "delay": args.delay,
            "reg_target": args.reg_target,
            "bit_index": args.bit_index,
            "num_bits": args.num_bits,
            "seed": args.seed,
        })
        injector = FaultInjector(
            mode=args.mode,
            num_faults=args.num_faults,
            first_delay=args.first_delay,
            tick_start=args.tick_start,
            delay=args.delay,
            reg_target=args.reg_target,
            bit_index=args.bit_index,
            num_bits=args.num_bits,
            seed=args.seed,
            cpu=cpu_core,
        )
        board.faulter = injector
        print("[python] FaultInjector created and attached to board.")
    else:
        print("[python] Running without FaultInjector.")

    print("[python] Running simulation ...")
    exit_event = sim.run()
    print(f"Simulation exited at tick={m5.curTick()}.")
    print(f"Exit event: {exit_event}")


main()


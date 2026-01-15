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
from pathlib import Path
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

from m5.objects import FaultInjector, MemFaultInjector

requires(isa_required=ISA.RISCV)

def make_board(cpu_type: CPUTypes, kernel, diskimg, opensbi, checkpoint_dir=None):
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
        checkpoint=Path(checkpoint_dir) if checkpoint_dir else None,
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
    
    # Register fault params (optional)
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
    
    # Memory fault params (optional)
    parser.add_argument("--fault-type", type=str, default="register", help="Type of fault: register or memory")
    parser.add_argument("--mem-target", type=str, default="0x0", help="Memory address for fault injection (hex)")
    parser.add_argument("--mem-addr-start", type=str, default=None, help="Start of memory address range for random mode (hex or decimal)")
    parser.add_argument("--mem-addr-end", type=str, default=None, help="End (exclusive) of memory address range for random mode (hex or decimal)")
    parser.add_argument("--mem-size", type=int, default=4, help="Memory access size (1, 2, 4, or 8)")
    args = parser.parse_args()

    cpu_type = CPUTypes.TIMING if args.cpu.upper() == "TIMING" else CPUTypes.ATOMIC

    print("Restoring checkpoint...")
    board = make_board(
        cpu_type,
        kernel=args.kernel,
        diskimg=args.disk,
        opensbi=args.opensbi,
        checkpoint_dir=args.checkpoint_dir,
    )

    sim = Simulator(board=board)
    print(f"[python] restored tick before creating injector: {m5.curTick()}")

    cpu_core = board.get_processor().get_cores()[0].get_simobject()

    if (not args.no_fault) and args.num_faults > 0:
        # Determine fault type
        fault_type = getattr(args, 'fault_type', 'register')
        
        if fault_type == "memory":
            # Determine parameters based on mode
            mem_target_addr = 0
            mem_addr_start = 0
            mem_addr_end = 0

            if args.mode == 0:
                if args.mem_addr_start is None or args.mem_addr_end is None:
                    raise ValueError("Random memory faults require --mem-addr-start and --mem-addr-end")
                try:
                    mem_addr_start = int(args.mem_addr_start, 0)
                    mem_addr_end = int(args.mem_addr_end, 0)
                except ValueError as exc:
                    raise ValueError(f"Invalid memory range value: {exc}")
                if mem_addr_end <= mem_addr_start:
                    raise ValueError("--mem-addr-end must be greater than --mem-addr-start for memory faults")
            else:
                try:
                    mem_target_addr = int(args.mem_target, 0)
                except ValueError:
                    print(f"Warning: Invalid memory address {args.mem_target}, using 0x0")
                    mem_target_addr = 0

            print("Creating MemFaultInjector with params:", {
                "mode": args.mode,
                "num_faults": args.num_faults,
                "first_delay": args.first_delay,
                "tick_start": args.tick_start,
                "delay": args.delay,
                "mem_target": hex(mem_target_addr),
                "mem_addr_start": hex(mem_addr_start) if mem_addr_start else None,
                "mem_addr_end": hex(mem_addr_end) if mem_addr_end else None,
                "bit_index": args.bit_index,
                "num_bits": args.num_bits,
                "mem_size": args.mem_size,
                "seed": args.seed,
            })

            system_path = board.path()
            if system_path.startswith("<orphan"):
                system_path = "board"
            
            injector = MemFaultInjector(
                mode=args.mode,
                num_faults=args.num_faults,
                first_delay=args.first_delay,
                tick_start=args.tick_start,
                delay=args.delay,
                mem_target=mem_target_addr,
                mem_addr_start=mem_addr_start,
                mem_addr_end=mem_addr_end,
                bit_index=args.bit_index,
                num_bits=args.num_bits,
                mem_size=args.mem_size,
                seed=args.seed,
                system_path=system_path,
            )
            board.mem_faulter = injector
            print("[python] MemFaultInjector created and attached to board.")
        
        else:
            # Create FaultInjector for register faults
            print("Creating FaultInjector (register) with params:", {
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
        print("[python] Running without fault injection.")

    # Set global system pointer for memory fault injector before running
    if hasattr(m5, 'cvar') and hasattr(m5.cvar, 'g_memfault_system'):
        m5.cvar.g_memfault_system = board

    print("[python] Running simulation ...")
    exit_event = sim.run()
    print(f"Simulation exited at tick={m5.curTick()}.")
    print(f"Exit event: {exit_event}")


main()


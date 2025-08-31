# restore_and_run.py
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

import m5, os

# import your SimObject python wrapper (must be at src/faulter/FaultInjector.py)
from m5.objects import FaultInjector
from m5.objects import *

requires(isa_required=ISA.RISCV)

# Paths 
OPENSBI = "/home/develop/Documents/THESIS/injectv/image/opensbi/build/platform/generic/firmware/fw_jump.elf"
DISKIMG = "/home/develop/Documents/THESIS/injectv/image/riscv_disk"
KERNEL  = "/home/develop/Documents/THESIS/injectv/image/linux/vmlinux"
CHECKPOINT_DIR = "checkpoint_after_boot"

root = Root(full_system = False)

def make_board(cpu_type: CPUTypes):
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
        bootloader=BootloaderResource(local_path=OPENSBI),
        disk_image=DiskImageResource(DISKIMG),
        kernel=KernelResource(local_path=KERNEL),
        #readfile_contents=RUNSCRIPT,   # optional
    )
    return board

def main():
    print("Restoring checkpoint with TIMING CPU...")
    board = make_board(CPUTypes.TIMING)

    # Create the Simulator with checkpoint restore. This will instantiate Root and restore
    sim = Simulator(board=board, checkpoint_path=CHECKPOINT_DIR)

    # At this point the checkpoint has been applied and m5.curTick() is the restored tick.
    print(f"[python] restored tick before creating injector: {m5.curTick()}")

    # Get the CPU core SimObject (pass the BaseCPU instance — not a ThreadContext)
    cpu_core = board.get_processor().get_cores()[0].get_simobject()

    # Instantiate the FaultInjector (use restored tick as tick_start so scheduling aligns)
    injector = FaultInjector(
        num_faults=1,
        first_delay=10000000,              # ticks after tick_start for first fault
        tick_start=m5.curTick(),       # restored tick (evaluated now, after restore)
        delay=5000,                    # ticks between faults
        num_bits=1,
        seed=1234,
        cpu=cpu_core,                  # pass the BaseCPU SimObject
    )

    # Attach the injector to Root so it is in the SimObject tree and startup() is called
    # You can use any attribute name; here we call it `fault_injector`.
    root.faulter = injector

    m5.instantiate()

    print("[python] FaultInjector created and attached to Root. Running simulation ...")
    exit_event = sim.run()

    print(f"Simulation exited at tick={m5.curTick()}.")
    print(f"Exit event: {exit_event}")


main()


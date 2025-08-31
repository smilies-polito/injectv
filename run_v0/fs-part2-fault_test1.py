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

from m5.objects import FaultInjector
from m5.objects import *

requires(isa_required=ISA.RISCV)

# Paths
OPENSBI = "/home/develop/Documents/THESIS/injectv/image/opensbi/build/platform/generic/firmware/fw_jump.elf"
DISKIMG = "/home/develop/Documents/THESIS/injectv/image/riscv_disk"
KERNEL  = "/home/develop/Documents/THESIS/injectv/image/linux/vmlinux"
CHECKPOINT_DIR = "checkpoint_after_boot"

# Remove this line. The Simulator will create the Root object for you.
# root = Root(full_system = False)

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
    )
    return board

def main():
    print("Restoring checkpoint with TIMING CPU...")
    board = make_board(CPUTypes.TIMING)

    # The Simulator handles creating the Root object and attaching the board.
    sim = Simulator(board=board, checkpoint_path=CHECKPOINT_DIR)

    print(f"[python] restored tick before creating injector: {m5.curTick()}")

    cpu_core = board.get_processor().get_cores()[0].get_simobject()

    print("Tick start:",m5.curTick())
    injector = FaultInjector(
        num_faults=100,
        first_delay=100000000,
        tick_start=618815353000,
        delay=500000,
        num_bits=1,
        seed=1234,
        cpu=cpu_core,
    )

    # Get the Root object from the Simulator and attach the board.
    # The Simulator automatically handles this, so this step is not needed.
    # The board is already attached by the Simulator.
    
    # Attach the injector to the board, which is already part of the hierarchy.
    board.faulter = injector

    # The Simulator takes care of calling _pre_instantiate and m5.instantiate.
    # You should not call them manually when using the Simulator class.
    # board._pre_instantiate()
    # m5.instantiate()

    print("[python] FaultInjector created and attached to board. Running simulation ...")
    exit_event = sim.run()

    print(f"Simulation exited at tick={m5.curTick()}.")
    print(f"Exit event: {exit_event}")

main()

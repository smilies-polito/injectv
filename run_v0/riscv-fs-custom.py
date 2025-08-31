"""
Boots Linux with a custom OpenSBI + BusyBox disk image, prints when booted,
creates a checkpoint after boot via in-guest `m5 exit`.
"""
from gem5.components.boards.riscv_board import RiscvBoard
from gem5.components.cachehierarchies.classic.private_l1_private_l2_walk_cache_hierarchy import \
    PrivateL1PrivateL2WalkCacheHierarchy
from gem5.components.memory import SingleChannelDDR3_1600
from gem5.components.processors.cpu_types import CPUTypes
from gem5.components.processors.simple_processor import SimpleProcessor
from gem5.isas import ISA
from gem5.simulate.simulator import Simulator
# Import specific resource types for clarity and to avoid deprecated warnings
from gem5.resources.resource import DiskImageResource, BootloaderResource, KernelResource
from gem5.utils.requires import requires

import m5

# Ensure the correct ISA is used
requires(isa_required=ISA.RISCV)

# System configuration
cache = PrivateL1PrivateL2WalkCacheHierarchy(
    l1d_size="32KiB", l1i_size="32KiB", l2_size="512KiB"
)
memory = SingleChannelDDR3_1600()
processor = SimpleProcessor(cpu_type=CPUTypes.TIMING, isa=ISA.RISCV, num_cores=1)

# Create the RiscvBoard. The board automatically sets up a default terminal
# and connects the UART to it.
board = RiscvBoard(
    clk_freq="1GHz",
    processor=processor,
    memory=memory,
    cache_hierarchy=cache,
)

# Set OpenSBI, kernel, and disk image using the appropriate Resource types.
# Note: fw_jump.elf is loaded as the bootloader, and vmlinux as the kernel.
# The OpenSBI fw_jump.elf expects the kernel to be loaded at 0x80200000,
# which the RiscvBoard's set_kernel_disk_workload handles by default for the kernel.
board.set_kernel_disk_workload(
    bootloader=BootloaderResource(local_path="/home/develop/Documents/THESIS/injectv/image/opensbi/build/platform/generic/firmware/fw_jump.elf"),
    disk_image=DiskImageResource("/home/develop/Documents/THESIS/injectv/image/riscv_disk"),
    kernel=KernelResource(local_path="/home/develop/Documents/THESIS/injectv/image/linux/vmlinux")
)

# Optional: You can configure the terminal to output to a file if needed.
# By default, it will listen on a port (usually 3456).
# board.platform.terminal.outfile = "m5out/terminal.log"

# Setup simulator
simulator = Simulator(board=board)


print("💻 gem5 starting. Linux is booting...")
print("⌛ Wait for m5 exit from guest system to trigger a checkpoint...")

# Run simulation — checkpoint will be triggered by in-guest `/bin/m5 exit`
exit_event = simulator.run()

# Check if the simulation ended with m5 exit
if exit_event.getCause() == "m5_exit instruction encountered":
    print("✅ Linux booted. m5 exit received.")
    print("💾 Saving checkpoint...")
    simulator.save_checkpoint("checkpoint_after_boot")
    print("✅ Checkpoint saved at: checkpoint_after_after_boot") # Corrected typo here
else:
    print(f"⚠️ Simulation exited unexpectedly: {exit_event.getCause()}")


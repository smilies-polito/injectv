from m5.params import *
from m5.SimObject import SimObject

class MemFaultInjector(SimObject):
    type = 'MemFaultInjector'
    cxx_header = "faulter/mem_fault_injector.hh"
    cxx_class = "gem5::MemFaultInjector"

    # Mode of operation
    mode = Param.Int("Mode of operation (0=random, 1=precise)")
    
    # Common fault parameters
    num_faults = Param.Int("Number of faults to generate")
    tick_start = Param.Tick("Base tick time reference")
    delay = Param.Tick("Interval between consecutive faults")
    num_bits = Param.Int("Number of bits per fault")
    seed = Param.Int("RNG seed")
    
    # Random mode parameters
    first_delay = Param.Tick(default=0, desc="Delay before first fault in random mode")
    mem_addr_start = Param.Addr(default=0, desc="Start of memory range for random faults")
    mem_addr_end = Param.Addr(default=0, desc="End of memory range for random faults")
    
    # Precise mode parameters
    mem_target = Param.Addr(default=0, desc="Target memory address for precise faults")
    bit_index = Param.Int(default=0, desc="Target start bit for precise faults")
    mem_size = Param.Int(default=4, desc="Size of memory access (1, 2, 4, or 8 bytes)")
    system_path = Param.String("", "Path to the owning System object")

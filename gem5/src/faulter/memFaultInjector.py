from m5.params import *
from m5.SimObject import SimObject

class MemFaultInjector(SimObject):
    type = 'MemFaultInjector'
    cxx_header = "faulter/mem_fault_injector.hh"
    cxx_class = "gem5::MemFaultInjector"

    # Mode of operation
    mode = Param.Int(0, "Mode of operation (0=random, 1=precise)")
    
    # Common fault parameters
    num_faults = Param.Int(0, "Number of faults to generate")
    tick_start = Param.Tick(0, "Base tick time reference")
    delay = Param.Tick(0, "Interval between consecutive faults")
    num_bits = Param.Int(0, "Number of bits per fault")
    seed = Param.Int(0, "RNG seed")
    
    # Random mode parameters
    first_delay = Param.Tick(0, "Delay before first fault in random mode")
    mem_addr_start = Param.Addr(0, "Start of memory range for random faults")
    mem_addr_end = Param.Addr(0, "End of memory range for random faults")
    
    # Precise mode parameters
    mem_target = Param.Addr(0, "Target memory address for precise faults")
    bit_index = Param.Int(0, "Target start bit for precise faults")
    mem_size = Param.Int(4, "Size of memory access (1, 2, 4, or 8 bytes)")
    system_path = Param.String("", "Path to the owning System object")

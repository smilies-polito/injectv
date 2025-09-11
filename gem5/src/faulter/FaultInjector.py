from m5.params import *
from m5.SimObject import SimObject

class FaultInjector(SimObject):
    type = 'FaultInjector'
    cxx_header = "faulter/fault_injector.hh"  # path relative to src/ if it's not in a subdir
    cxx_class = "gem5::FaultInjector"

    # Match exactly what's in FaultInjectorParams
    mode = Param.Int("Mode of operation")
    num_faults = Param.Int("Number of faults to generate")
    first_delay = Param.Tick("Delay before first fault")
    tick_start = Param.Tick("Base tick time reference")
    delay = Param.Tick("Interval between consecutive faults")
    reg_target = Param.String("Register name")
    bit_index = Param.Int("Target bit / Targert start bit")
    num_bits = Param.Int("Number of bits per fault")
    seed = Param.Int("RNG seed")
    cpu = Param.BaseCPU("CPU to extract the thread context from")

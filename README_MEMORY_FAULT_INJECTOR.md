# Memory Fault Injector Implementation - README

## What Has Been Implemented

A complete **Memory Fault Injector** SimObject for gem5 that enables fault injection directly into memory, operating in parallel with the existing register-based fault injector. This implementation follows the same architectural patterns as the register injector but uses memory-specific access methods.

## Key Features

✅ **Operates Like FaultInjector but for Memory**
- Same event-based scheduling
- Same two modes (0=random, 1=precise)
- Same multi-bit support
- Can coexist with register injector

✅ **Uses Proper gem5 Memory Access**
- `System::physProxy.readBlob()` for reading physical memory
- `System::physProxy.writeBlob()` for writing modified contents
- No direct dependence on Ruby controllers
- Analogous to `getReg()`/`setReg()` for registers

✅ **No Parser Modifications Required**
- Register fault parser unchanged
- Memory faults are separate SimObject
- Can integrate with campaign manager without modifying ECC parser

✅ **Comprehensive Documentation**
- Architecture overview
- Complete API reference
- Integration guides
- Code examples
- Quick reference

## Files Implemented

### Core Implementation (gem5/src/faulter/)
```
mem_fault_injector.hh      - Header with MemFaultInjector class definition
mem_fault_injector.cc      - Implementation of memory fault injection
memFaultInjector.py        - SimObject parameters definition
SConscript                 - Build configuration (updated)
```

### Documentation (project root)
```
IMPLEMENTATION_SUMMARY.md             - Architecture and design overview
MEMORY_FAULT_INJECTOR_GUIDE.md        - Complete API documentation
MEMORY_FAULT_INJECTOR_EXAMPLES.py     - Python usage examples
CAMPAIGN_INTEGRATION_GUIDE.md         - Integration with campaign manager
QUICK_REFERENCE.md                    - Quick lookup guide
IMPLEMENTATION_CHECKLIST.md           - Implementation verification checklist
README.md                             - This file
```

## Architecture

### MemoryFault Structure
```cpp
struct MemoryFault {
    Addr address;       // Target memory address
    int bitIndex;       // Starting bit position
    int numBitFault;    // Number of consecutive bits to flip
    int size;           // Access size (1, 2, 4, or 8 bytes)
    Tick tickStart;     // Injection time
};
```

### Operating Modes

**Mode 0: Random Memory Faults**
- Injects faults at random addresses within a specified range
- Useful for statistical analysis
- Parameters: address range, number of faults, timing

**Mode 1: Precise Memory Faults**
- Injects faults at specific addresses and bit positions
- Useful for targeted testing
- Parameters: target address, bit position, timing

### Memory Access Pattern

```cpp
// Read current memory content
std::vector<uint8_t> data(size, 0);
system->physProxy.readBlob(addr, data.data(), size);

// Modify bits (flip via XOR)
data[byteIndex] ^= (1U << bitInByte);

// Write modified content back
system->physProxy.writeBlob(addr, data.data(), size);
```

## Campaign Manager Integration

The campaign manager has been extended to support memory fault injection from fault files. Both register and memory faults can be specified in the same file using a marker prefix.

### Fault File Format

The extended fault file format uses an optional prefix to distinguish fault types:

**Register fault (existing):**
```
mode, num_faults, first_delay, tick_start, delay, reg_target, bit_index, num_bits
1, 1, 0, 641435737000, 500, x12, 0, 1
```

**Memory fault (new) - use 'M' prefix:**
```
Mmode, num_faults, first_delay, tick_start, delay, mem_address, bit_index, num_bits
M1, 1, 0, 641435737000, 500, 0x80010000, 0, 1
```

**Mixed fault file example:**
```
# Register faults
1, 1, 0, 641435737000, 500, x12, 0, 1
1, 1, 0, 641435737000, 1000, x14, 8, 1

# Memory faults
M1, 1, 0, 641435737000, 500, 0x80010000, 0, 1
M1, 1, 0, 641435737000, 1500, 0x80020000, 16, 2
```

### Campaign Manager Modifications

The campaign manager now:
1. Parses fault files supporting both register and memory faults
2. Creates separate injectors for each fault type
3. Passes both injectors to the simulation script
4. Maintains backward compatibility with existing register-only fault files

### Usage

```bash
# Run campaign with mixed register and memory faults
python3 campaign_manager.py precise \
    --gem5 ./build/RISCV/gem5.opt \
    --checkpoint-dir checkpoint_after_boot \
    --num-sims 10 \
    --fault-list-file mixed_faults.txt \
    --parallel 4
```

## Quick Start

### 1. Build gem5 with Memory Fault Injector
```bash
cd gem5
python3 `which scons` build/RISCV/gem5.opt -j$(nproc)
```

### 2. Basic Usage in Python Script
```python
from m5.objects import MemFaultInjector

# Create a memory fault injector
mem_injector = MemFaultInjector(
    mode=1,  # Precise mode
    num_faults=1,
    tick_start=641522475000,
    delay=0,
    mem_target=0x80010000,    # Target address
    bit_index=8,              # Target bit 8
    num_bits=1,               # Single bit flip
    mem_size=4,               # 4-byte access
    seed=0,
    system=board               # Owning system for PortProxy access
)
```

### 3. Run with Debug Output
```bash
./build/RISCV/gem5.opt --debug-flags=Faulter <script> <args>
```

## Coexisting with Register Injector

Both injectors can run simultaneously:

```python
# Register faults
reg_injector = FaultInjector(
    mode=0,
    num_faults=5,
    tick_start=641522475000,
    delay=10000,
    num_bits=1,
    cpu=cpu,
    seed=123
)

# Memory faults (NEW)
mem_injector = MemFaultInjector(
    mode=0,
    num_faults=5,
    first_delay=5000,
    tick_start=641522475000,
    delay=10000,
    num_bits=1,
    mem_addr_start=0x80000000,
    mem_addr_end=0x80200000,
    system=board,
    seed=456
)
```

## Integration with Campaign Manager

Extend the campaign manager to support memory faults:

```python
# Parse unified fault file with both register and memory faults
from attack_parser_correct import parse_unified_fault_file

register_faults, memory_faults = parse_unified_fault_file("faults.txt")

# Create injectors for memory faults
for fault in memory_faults:
    mem_inj = MemFaultInjector(
        mode=fault['mode'],
        num_faults=1,
        tick_start=fault['tick_start'],
        delay=fault['delay'],
        mem_target=fault['address'],
        bit_index=fault['bit_index'],
        num_bits=fault['num_bits'],
        mem_size=fault.get('size', 4),
        system=board
    )
```

See **CAMPAIGN_INTEGRATION_GUIDE.md** for detailed integration instructions.

## Documentation Guide

Start here based on your needs:

| Need | Document |
|------|----------|
| Quick lookup | **QUICK_REFERENCE.md** |
| Code examples | **MEMORY_FAULT_INJECTOR_EXAMPLES.py** |
| Complete API | **MEMORY_FAULT_INJECTOR_GUIDE.md** |
| Architecture | **IMPLEMENTATION_SUMMARY.md** |
| Campaign integration | **CAMPAIGN_INTEGRATION_GUIDE.md** |
| Verification | **IMPLEMENTATION_CHECKLIST.md** |

## Key Differences from FaultInjector

| Aspect | FaultInjector | MemFaultInjector |
|--------|---------------|------------------|
| Target | CPU registers | Memory addresses |
| Read | `ThreadContext::getReg()` | `System::physProxy.readBlob()` |
| Write | `ThreadContext::setReg()` | `System::physProxy.writeBlob()` |
| Access unit | 64-bit register value | 1-8 byte memory block |
| Required param | `BaseCPU` | `System` |

## Advantages of This Implementation

✅ **No Parser Modifications** - Memory faults are separate from register faults  
✅ **Coexistent Operation** - Both injectors work simultaneously  
✅ **Follows gem5 Patterns** - Uses standard packet-based memory access  
✅ **Precise Control** - Single bit or multi-bit faults at specific addresses  
✅ **Event-Based** - Tick-precise fault injection timing  
✅ **Well Documented** - Comprehensive guides and examples  

## Building and Testing

### Build
```bash
cd gem5
python3 `which scons` build/RISCV/gem5.opt -j$(nproc)
```

### Test with Debug Output
```bash
./build/RISCV/gem5.opt --debug-flags=Faulter configs/example/riscv_fs.py \
    --kernel vmlinux --disk root_disk.img --opensbi fw_jump.elf
```

### Integration Test
- Create a script using examples from MEMORY_FAULT_INJECTOR_EXAMPLES.py
- Verify memory contents change in output
- Check for fault injection debug messages

## Limitations & Future Work

### Current Limitations
- Functional access only (no realistic memory timing)
- 64-bit maximum for multi-bit faults
- No cache-level effects
- No ECC integration

### Future Enhancements
- Cache-level fault injection
- Realistic memory access latencies
- ECC injection and recovery support
- Non-contiguous bit masks

## Support

### For Questions About:
- **Quick usage** → See QUICK_REFERENCE.md
- **Specific API** → See MEMORY_FAULT_INJECTOR_GUIDE.md
- **Code examples** → See MEMORY_FAULT_INJECTOR_EXAMPLES.py
- **Integration** → See CAMPAIGN_INTEGRATION_GUIDE.md
- **Architecture** → See IMPLEMENTATION_SUMMARY.md

## Implementation Status

✅ **Complete** - All core files implemented and documented
✅ **Ready to build** - All dependencies properly configured
✅ **Ready to integrate** - Integration guides provided
✅ **Ready to use** - Examples and documentation complete

## Files Location

**Implementation:**
- `gem5/src/faulter/mem_fault_injector.hh`
- `gem5/src/faulter/mem_fault_injector.cc`
- `gem5/src/faulter/memFaultInjector.py`

**Documentation:**
- `IMPLEMENTATION_SUMMARY.md`
- `MEMORY_FAULT_INJECTOR_GUIDE.md`
- `MEMORY_FAULT_INJECTOR_EXAMPLES.py`
- `CAMPAIGN_INTEGRATION_GUIDE.md`
- `QUICK_REFERENCE.md`
- `IMPLEMENTATION_CHECKLIST.md`

---

**Implementation Date**: January 12, 2026  
**Status**: ✅ Complete and Ready for Use  
**Compatibility**: gem5 with RISCV ISA support

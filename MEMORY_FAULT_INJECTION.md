# Memory Fault Injection in this Project (gem5 + Campaign Manager)

## 1. Summary

This repository extends gem5’s existing *register* fault injection flow with a **memory fault injection** flow. The result is:

- A new gem5 SimObject: `MemFaultInjector`
- A unified Python runner (`runner/restore_and_run.py`) that can attach either the register injector (`FaultInjector`) or the memory injector (`MemFaultInjector`)
- A campaign manager (`runner/campaign_manager.py`) that supports:
  - **Random campaigns** for *either* register *or* memory faults (selected by the presence of memory-range parameters)
  - **Precise campaigns** from a unified fault file which may contain *both* register and memory fault lines


## 2. What Was Modified / Added

### 2.1 gem5 (C++ + SimObject registration)

**New / modified files:**

- `gem5/src/faulter/mem_fault_injector.hh`
- `gem5/src/faulter/mem_fault_injector.cc`
- `gem5/src/faulter/memFaultInjector.py` (SimObject parameter definition)
- `gem5/src/faulter/SConscript` (register SimObject + compile C++ sources)

**What these changes do:**

- Introduce `gem5::MemFaultInjector` as a `SimObject`.
- Provide two modes:
  - **Mode 0 (random):** generate faults at random addresses in a *range*.
  - **Mode 1 (precise):** inject at a specific address/bit position.
- Schedule faults using gem5’s event queue (`startup()` schedules events at the chosen ticks).
- Perform the injection using **functional** physical memory accesses:
  - `system->physProxy.readBlob(addr, ...)`
  - bitflip(s)
  - `system->physProxy.writeBlob(addr, ...)`


### 2.2 Python runner (`restore_and_run.py`)

**Modified file:**

- `runner/restore_and_run.py`

**What changed:**

- Adds argument parsing and dispatch logic so the run can attach:
  - `FaultInjector` (register faults)
  - `MemFaultInjector` (memory faults)
- Adds memory-specific arguments for memory injection:
  - `--mem-addr-start`, `--mem-addr-end` for **random** mode (`mode=0`)
  - `--mem-target` for **precise** mode (`mode=1`)
- Passes `system_path` to `MemFaultInjector` so the C++ object can resolve the owning `System` at `startup()` time.


### 2.3 Campaign Manager (`campaign_manager.py`)

**Modified file:**

- `runner/campaign_manager.py`

**What changed (random campaigns):**

- Random campaigns default to **register** injection.
- If you provide a **memory range** (`--mem-addr-start` and `--mem-addr-end`) the campaign manager automatically switches the random campaign to **memory** injection.

This was a deliberate design choice to avoid adding a required “selector” flag: the presence/absence of memory parameters decides the injection type.

**What changed (precise campaigns):**

- Precise campaigns can read a *unified* fault file which contains both register faults and memory faults.
- For memory fault lines, the manager passes `--fault-type memory` and `--mem-target ...` into `restore_and_run.py`.


### 2.4 Unified fault-file parsing (`attack_parser_correct.py`)

**Modified file:**

- `runner/attack_parser_correct.py`

**What changed:**

- Adds `parse_unified_fault_file(...)`.
- Supports file lines prefixed with:
  - `M` → memory fault
  - `R` or no prefix → register fault (backwards compatible)


## 3. How Memory Fault Injection Works

### 3.1 High-level flow

1. **Campaign manager** launches multiple gem5 runs (random/precise campaign).
2. Each run executes `runner/restore_and_run.py` inside gem5.
3. `restore_and_run.py`:
   - restores from the checkpoint
   - creates either `FaultInjector` (register) or `MemFaultInjector` (memory)
   - attaches the injector to the board
4. gem5 instantiates all objects.
5. On `startup()`, `MemFaultInjector`:
   - resolves `system_path` to a `System*`
   - builds a list of scheduled fault events (random or precise)
   - schedules them into the event queue
6. When each event triggers:
   - the injector performs a functional read (`physProxy.readBlob`)
   - flips one or multiple bits
   - writes back (`physProxy.writeBlob`)


### 3.2 Random vs Precise memory injection

#### Random (mode = 0)

- Requires an **address range**:
  - `mem_addr_start` (inclusive)
  - `mem_addr_end` (exclusive)
- The C++ implementation checks:
  - `mem_addr_end > mem_addr_start`
  - otherwise you get: `ValueError: Memory address range invalid: end <= start`
- Fault addresses are drawn uniformly from `[mem_addr_start, mem_addr_end)`.

Important note: the current random implementation also randomly chooses a memory access size (1/2/3/4 bytes) inside gem5. Even if a `mem_size` parameter is supplied, mode 0 currently uses its internal distribution.

#### Precise (mode = 1)

- Targets one exact address (`mem_target`) and flips at a specified bit index.
- If a line specifies multiple faults, they are scheduled `delay` ticks apart.


### 3.3 Addressing model

- Memory addresses are treated as **physical addresses** from gem5’s perspective.
- Reads/writes use `System::physProxy`, so injection is *functional* and bypasses timing effects.

Optional virtual-address support (PC-from-trace workflow):

- If you want to target an address taken from the CPU trace (e.g., the printed PC like `0x107fc`), that address is often a **guest virtual address**.
- This project adds an optional mode where `MemFaultInjector` can translate a virtual address to a physical address using the CPU MMU at injection time.
  - CLI: pass `--is-vaddr` (and optionally `--tc-index 0`).
  - Internally this uses `ThreadContext::getMMUPtr()->translateFunctional(..., BaseMMU::Execute)` and then injects via `physProxy` at the resolved paddr.

Per-fault (precise campaign) control via fault file:

- In a **precise** campaign, you can mix physical and virtual targets *in the same fault file* by prefixing the memory address token:
  - `v0x107fc` → treat as virtual address (translate then inject)
  - `0x80010000` → treat as physical address (default)
  - `p0x80010000` → explicit physical (same as default)

In practice this means:

- There is no guest virtual-address translation involved (no page tables, no MMU).
- If you pick an address that maps to a memory-mapped device region (MMIO) instead of RAM, the functional access may hit a device register model rather than DRAM. To see a “bitflip in RAM”, your addresses must fall inside a RAM range.


### 3.4 What `physProxy` actually is (and what level it controls)

`System::physProxy` in gem5 is a `PortProxy` (see gem5’s `mem/port_proxy.hh`). Port proxies exist specifically for **debug / inspection / initialization style accesses**: places where something that is *not* a CPU pipeline wants to read/write memory “from the outside”.

Key properties (what you control):

- **Control level:** the *simulated hardware memory system*, not guest software.
  - The injector is not executing instructions, not doing loads/stores through a CPU core, and not depending on the guest OS.
  - Instead it constructs gem5 memory `Packet`s and injects them into the memory system using the **functional request protocol**.

- **Addressing level:** strictly **physical addresses**.
  - `PortProxy` explicitly documents that addresses are interpreted as physical.
  - This is why a userspace virtual pointer inside Linux is not directly usable unless you translate it to the backing physical address.

- **What it operates on:** whatever object responds to that physical address in the gem5 memory map.
  - For RAM addresses, the access ultimately updates the backing store of the memory subsystem (e.g., DRAM controller / memory object).
  - For MMIO addresses, it can be handled by a device model.

How the access is performed (what “functional” means):

- A functional access is an *instantaneous* read/write that does **not** model timing.
  - No latency, no queuing delays, no bandwidth contention, no cache-miss penalty.
  - This is intentional: functional accesses are meant for “peek/poke” operations.

- Concretely, `PortProxy::readBlobPhys` / `writeBlobPhys` split the request into cache-line sized chunks and send `MemCmd::ReadReq` / `MemCmd::WriteReq` packets via `sendFunctional(...)`.

Visibility implications (important when interpreting results):

- Because this is not a timed CPU access, it does not inherently create a realistic coherence transaction. It modifies the memory system state “out of band”.
- Whether a CPU observes the modified value on the next load depends on the cache/coherence model and what copies exist.
  - In many gem5 configurations, functional accesses are implemented so they can locate and update the current copy (including in caches) via each component’s functional handler.
  - However, you should still treat it as *debug-level modification*, not a modeled “bus transaction”. If you need microarchitecturally faithful visibility (e.g., coherence races), you would inject via timed requests or via a CPU-visible path instead.

Why this is still useful for fault injection:

- It guarantees the “bit flip” actually changes a byte/word in the simulated physical address space.
- It is deterministic and easy to schedule at exact ticks using the event queue.
- It avoids entangling fault injection with the guest OS, page tables, and privileged code.


## 4. Parameters Reference

### 4.1 Parameters shared by register and memory injectors

These are passed to both injectors:

- `--mode`
  - `0` random
  - `1` precise
- `--num-faults` : how many faults to generate/inject
- `--first-delay` : additional delay before first fault (mainly used by mode 0)
- `--tick-start` : baseline tick reference
- `--delay` : tick interval between consecutive faults
- `--num-bits` : number of consecutive bits to flip per fault
- `--seed` : RNG seed
- `--bit-index` : used by precise flows (memory and register), optional in random flows


### 4.2 Memory-specific parameters

#### Random memory mode (mode=0)

- `--mem-addr-start` (required)
- `--mem-addr-end` (required, **exclusive** end)

#### Precise memory mode (mode=1)

- `--mem-target` (required)
- `--mem-size` (required for precise memory faults; typical values 1/2/4/8)


### 4.3 Fault-file (precise campaign) fields

The unified fault file parser expects (at least) 7 fields per line:

- `mode, first_delay, tick_start, delay, target, bit_index, num_bits`

Where:

- Register fault lines: `target` is `reg_target` (e.g. `x10`)
- Memory fault lines: `target` is `mem_address` (e.g. `0x80010000`)

Optional field 8 for memory: `mem_size` (defaults to 4 bytes if omitted).

Examples:

- Register:
  - `1,0,641522475000,500,x12,0,1`
- Memory:
  - `M1,0,641522475000,500,0x80010000,0,1,4`


## 5. How to Use

### 5.1 Prerequisite: golden baseline

Random and precise campaign modes require `--golden-outdir` containing a `baseline.json` to derive a timeout. Run the golden baseline first.


### 5.2 Random register campaign (example)

This is the original workflow (no memory parameters → register injection):

```bash
python3 runner/campaign_manager.py random \
  --gem5 ./gem5/build/RISCV/gem5.opt \
  --opensbi ./image/fw_jump.elf \
  --disk ./image/riscv_disk \
  --kernel ./image/vmlinux \
  --checkpoint-dir test_run/boot_checkpoint \
  --golden-outdir test_run/m5out_golden \
  --num-sims 5 --parallel 3 \
  --num-faults 6 --first-delay 100 \
  --tick-start 641522475000 --delay 50000 --num-bits 2 \
  --outdir-prefix test_run/rand_reg
```


### 5.3 Random memory campaign (example)

For random memory injection you must provide a range (`--mem-addr-start` and `--mem-addr-end`). The end is **exclusive**.

```bash
python3 runner/campaign_manager.py random \
  --gem5 ./gem5/build/RISCV/gem5.opt \
  --opensbi ./image/fw_jump.elf \
  --disk ./image/riscv_disk \
  --kernel ./image/vmlinux \
  --checkpoint-dir test_run/boot_checkpoint \
  --golden-outdir test_run/m5out_golden \
  --num-sims 5 --parallel 3 \
  --num-faults 6 --first-delay 100 \
  --tick-start 641522475000 --delay 50000 --num-bits 2 \
  --mem-addr-start 0x80000000 --mem-addr-end 0x80010000 \
  --outdir-prefix test_run/rand_mem
```


### 5.4 Precise campaign with a unified fault file (mixed register + memory)

Create a file, e.g. `fault_file`:

```text
# Register faults
1,0,641522475000,500,x12,0,1

# Memory faults (prefix with M)
M1,0,641522475500,500,0x80010000,0,1,4
M1,0,641522476000,500,0x80010100,3,2,4
```

Run the precise campaign:

```bash
python3 runner/campaign_manager.py precise \
  --gem5 ./gem5/build/RISCV/gem5.opt \
  --opensbi ./image/fw_jump.elf \
  --disk ./image/riscv_disk \
  --kernel ./image/vmlinux \
  --checkpoint-dir test_run/boot_checkpoint \
  --golden-outdir test_run/m5out_golden \
  --fault-list-file fault_file \
  --parallel 3 \
  --outdir-prefix test_run/precise_mixed
```


## 6. Debugging and Troubleshooting

### 6.1 “Memory address range invalid: end <= start”

This means gem5’s `MemFaultInjector` was started in **mode 0** but received an invalid range.

Fix:
- Provide both `--mem-addr-start` and `--mem-addr-end`
- Ensure `end > start`
- Remember: `end` is **exclusive** (so `start=0x80000000`, `end=0x80000000` is empty and invalid)


### 6.2 Verifying the injector is active

In each instance output directory, check `gem5_output.log` for lines like:

- `[python] MemFaultInjector created and attached to board.`
- `[MemFaultInjector] MemFaultInjector::startup() - scheduling ...`
- `[MemFaultInjector] Injecting memory fault at tick ...`


### 6.3 Notes on “mem-size” in random mode

In the current C++ implementation, random mode chooses a random size internally (1–4 bytes). If you need `mem_size` to be fixed in random mode, the C++ builder should be updated to use a fixed size or a user-provided distribution.


## 7. Known Limitations

- Memory faults use **functional** accesses (`physProxy`) which do not model timing.
- Random-mode bit index distribution is currently bounded by `MAXMEMSIZE` (64 bits) even if the randomly chosen size is smaller.
- Random-mode currently chooses a random size 1–4 bytes (not 8) in `mem_fault_injector.cc`.


## 8. Quick “Which mode am I using?”

- **Random register campaign:** no `--mem-addr-start/--mem-addr-end`
- **Random memory campaign:** supply `--mem-addr-start/--mem-addr-end`
- **Precise register faults:** in the fault file without prefix (or `R` prefix)
- **Precise memory faults:** in the fault file with `M` prefix (optional extra `mem_size` field)

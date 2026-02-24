# README --- Ranked Register Injection Points (RISC-V, gem5)

This document describes the script:

    tooling/registerFaultFinderV2.py

## Purpose

The script analyzes:

-   a **gem5 trace** (tick + PC)
-   a **RISC-V ELF**

and produces a **ranked list of candidate injection points** for fault
injection, ready to be used in your framework (e.g., InjectV).

It is **execution-aware**: it does not generate random candidates, but
only considers instructions that were actually executed and assigns a
score based on control-flow, register reuse, and divergence heuristics.

It supports:

1.  **Register fault ranking** (main output)
2.  Optional **instruction skip / NOP-skippable** analysis
3.  Optional (`--multi-inj`) decomposition of a `diff_mask` into
    multiple memory injections

The final output is a **JSON file** containing scores, reasons, and
ready-to-use fault strings.

------------------------------------------------------------------------

# Dependencies

-   Python 3
-   `pyelftools` (required)

Install:

``` bash
pip install pyelftools
```

`pyelftools` is used to:

-   read the `.text` section
-   obtain the section virtual address (`sh_addr`)
-   reconstruct the `PC → instruction encoding` mapping

------------------------------------------------------------------------

# Required Inputs

## 1) ELF (`--elf`)

Used to:

-   reconstruct 16/32-bit instructions
-   correctly map trace PCs to instruction bytes

------------------------------------------------------------------------

## 2) Trace (`--trace`)

Each line must contain:

-   a numeric tick
-   a PC in `0x...` format

Regex used:

    ^\s*(\d+):?.*?(0x[0-9a-fA-F]+)

------------------------------------------------------------------------

## 3) Second trace (optional, `--trace2`)

Used to:

-   detect divergence between two runs
-   assign bonus to candidates near divergence

Typical case:

-   success trace
-   failure trace

------------------------------------------------------------------------

# Quickstart

## Single trace

``` bash
python3 tooling/registerFaultFinderV2.py   --elf binary.elf   --trace trace.txt   --out ranked.json
```

## Two-trace mode

``` bash
python3 tooling/registerFaultFinderV2.py   --elf binary.elf   --trace success.txt   --trace2 failure.txt   --div-window 512   --out ranked.json
```

------------------------------------------------------------------------

# Output JSON

Each entry represents a candidate:

    (PC, reg_target, tick_start)

Main fields:

-   `pc` --- instruction PC (hex)
-   `score` --- aggregated score
-   `reasons` --- scoring explanations
-   `fault` --- injection parameters
-   `fault.fault_string` --- ready-to-use fault-file string

------------------------------------------------------------------------

## Deduplication (default ON)

With `--dedup-pc-reg` (default):

-   candidates are deduplicated by `(pc, reg_target)`
-   the highest scoring tick is kept
-   alternative ticks are stored in `other_ticks` (max `--other-ticks`)

Disable:

``` bash
--no-dedup-pc-reg
```

------------------------------------------------------------------------

# Fault String Format

## Register Fault (7 fields)

    mode,first_delay,tick_start,delay,reg_target,bit_index,num_bits

Example:

    1,0,2600880906000,0,x15,0,1

Meaning:

-   `mode` → typically `1` (precise)
-   `tick_start` → injection time
-   `reg_target` → integer register (`xN`)
-   `bit_index`, `num_bits` → consecutive bits to flip

------------------------------------------------------------------------

## Memory Fault (prefix `M`)

    Mmode,first_delay,tick_start,delay,mem_address,bit_index,num_bits[,mem_size]

Example:

    M1,0,2600880906000,0,0x1451c,4,3,4

Memory faults are generated only under:

    nop.multi_inj

------------------------------------------------------------------------

# Scoring Overview

The `score` is the sum of heuristic contributions. Each contribution
adds a string to `reasons`.

Main heuristics:

-   `branch-operand`
-   `border-branch(unvisited-successor)`
-   `write-before-use(lookahead=N)`
-   `near-divergence` (requires `--trace2`)
-   `last-control-flow-in-prefix`

------------------------------------------------------------------------

# NOP / Instruction Skip (optional)

Enable:

``` bash
--nop-info
```

Additional fields:

-   `original`
-   `target` (NOP encoding)
-   `diff_mask = original XOR target`

Metrics:

-   `exact_run`
-   `window`
-   `popcount`

Feasibility:

-   `model ∈ { exact, window, popcount }`
-   `k = budget`
-   `possible = true/false`

Models:

-   `exact` → perfect consecutive run
-   `window` → bits inside window ≤ K
-   `popcount` → ≤ K arbitrary bit flips

Add score weight:

``` bash
--nop-weight 2.0

------------------------------------------------------------------------

## NOP overlap diagnostics (`--nop-stats`)

When you suspect there is no overlap between:

- instructions that are NOP-possible (static property of `.text`), and
- candidate PCs selected by the register ranking heuristics,

enable:

``` bash
--nop-stats
```

It prints:

- how many `.text` instructions are NOP-possible under `(nop-model, k)`
- how many *executed PCs resolved in .text* are NOP-possible
- how many *unique candidate PCs* are NOP-possible

This helps distinguish:

- "NOP-possible instructions are rare" vs
- "they exist and are executed, but the ranking never selects them"

Example:

``` bash
python3 tooling/registerFaultFinderV2.py \
    --elf image/verifypin_0 \
    --trace test_run/m5out_golden_success/instance_0/trace \
    --nop-model exact --nop-max-bits 6 \
    --nop-stats \
    --out ranked.json
```
```

------------------------------------------------------------------------

# Multi Injection (`--multi-inj`)

Decomposes `diff_mask` into consecutive runs of 1s.

JSON fields:

-   `nop.multi_inj.min_faults`
-   `nop.multi_inj.faults[]`

Each entry contains a memory `fault_string`.

Implementation details:

- `multi_inj` is computed by splitting `diff_mask` into runs of 1s.
- Each run becomes one **memory fault** line targeting `mem_address = pc + (start_bit // 8)` and `bit_index = start_bit % 8`.
- The generated `fault_string` includes an explicit `mem_size` as the 8th field (2 or 4), to reduce unintended effects on neighboring instructions.

Note:

The current runner executes **one fault per simulation**.\
`multi_inj` therefore represents a theoretical plan unless the
runner/injector is extended to support multiple simultaneous faults.

------------------------------------------------------------------------

# Useful Commands

## Limit output

``` bash
--topk 200
```

## Enable NOP scoring

``` bash
python3 tooling/registerFaultFinderV2.py   --elf a.elf --trace t.txt   --nop-info   --nop-model window --nop-max-bits 8   --nop-weight 2.0   --out ranked.json

## Dump executed NOP-possible instruction-skip faults (`--dump-nop-exec`)

If you want a fault-file containing only memory injections for PCs that:

- are executed in the trace, and
- are NOP-possible under the selected model,

use:

``` bash
python3 tooling/registerFaultFinderV2.py \
    --elf image/verifypin_0 \
    --trace test_run/m5out_golden_success/instance_0/trace \
    --nop-model exact --nop-max-bits 6 \
    --dump-nop-exec nop_exec_faults.txt \
    --nop-exec-max-ticks 1 \
    --out ranked.json
```

Notes:

- This export currently supports **single-injection** cases only (i.e., `exact_run` exists).
- Output lines are memory faults (`M...`) with `mem_size` as 8th field.
```

## Extract register fault file

``` bash
jq -r '.[].fault.fault_string' ranked.json > fault_register.txt
```

## Extract memory multi-injection faults

``` bash
jq -r '.[].nop.multi_inj.faults[].fault_string' ranked.json > fault_memory_multi.txt
```

------------------------------------------------------------------------

# Troubleshooting

## Few decoded events

Likely mismatch between:

-   trace PC values
-   ELF `.text` VMA

## `nop.possible = false` almost always

With `--nop-model exact` this is expected.\
Try `window` or `popcount` for a less strict feasibility model.
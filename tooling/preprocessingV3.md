# Preprocessing V3 — Ranked Injection Point Preprocessing (RISC‑V, gem5)

This document describes:

- `tooling/registerFaultFinderV3.py`

It is a **trace-aware preprocessing tool**: it reads a gem5 exec-like trace (tick + PC) plus a RISC‑V ELF and produces a **ranked list of candidate fault injection points** (register faults), with optional metadata for instruction-skip (NOP) feasibility.

Compared to V2, V3 adds extra *generic* signals that only depend on the available trace (tick+PC) and the ELF.

---

## Dependencies

- Python 3
- `pyelftools`

Install:

```bash
pip install pyelftools
```

---

## Inputs

### 1) ELF (`--elf`)

Used to parse `.text` and build a mapping:

- `PC → instruction encoding` (16-bit RVC or 32-bit)

### 2) Trace (`--trace`)

Each line must contain:

- a numeric tick
- a PC in `0x...`

Regex used:

```
^\s*(\d+):?.*?(0x[0-9a-fA-F]+)
```

### 3) Second trace (optional, `--trace2`)

Enables the **divergence window** heuristic (bonus for candidates near the first divergence between two traces).

Typical use:

- success trace vs failure trace

---

## Quickstart

### Single trace

```bash
python3 tooling/registerFaultFinderV3.py \
  --elf image/verifypin_0 \
  --trace test_run/m5out_golden_success/instance_0/trace \
  --out ranked_v3.json
```

### Two traces (divergence-aware)

```bash
python3 tooling/registerFaultFinderV3.py \
  --elf image/verifypin_0 \
  --trace test_run/m5out_golden_success/instance_0/trace \
  --trace2 test_run/m5out_boot_success/instance_0/trace \
  --div-window 512 \
  --out ranked_v3.json
```

---

## Output

The output file (default `ranked_injection_points.json`) is a JSON array. Each entry represents a candidate:

- `candidate`: 1-based candidate index (for readability)
- `pc`: instruction address (hex string)
- `score`: aggregated score (rounded to 2 decimals)
- `reasons`: list of reasons that contributed to the score
- `fault`: register fault parameters, including a ready-to-use `fault_string`
- `other_ticks`: alternative ticks for the same `(pc, reg)` group (when dedup is enabled)
- `nop`: optional NOP-skippability metadata (only with `--nop-info`)
- `flip`: optional list of instruction semantic transformations (only with `--flip-instruction`)

### Fault string format (register, 7 fields)

```
mode,first_delay,tick_start,delay,reg_target,bit_index,num_bits
```

Example:

```
1,0,2600880906000,0,x15,0,1
```

---

## Deduplication

Default behavior is **ON**: candidates are deduplicated by `(pc, reg_target)` and only the best tick is kept as `tick_start`.

- Keep more alternative ticks with `--other-ticks N`
- Disable grouping with `--no-dedup-pc-reg` (keeps pure tick-level candidates)

---

## Scoring heuristics (overview)

V3’s `score` is the sum of multiple heuristic contributions. Each contribution adds a label into `reasons`.

### Common reasons (from V2)

- `branch-operand`: branch operand register at the branch instruction
- `border-branch(unvisited-successor)`: branch with a successor not seen in the decoded trace
- `write-before-use(lookahead=N)`: 32-bit writes whose `rd` is used soon
- `near-divergence`: candidates in the window preceding the first divergence (requires `--trace2`)
- `last-control-flow-in-prefix`: boost operands of the last control-flow instruction before divergence

### V3 reasons (new generic signals)

#### 1) Basic-block hotness

- Reason: `bb-hot(freq=...)`
- Intuition: instructions in frequently-entered blocks are often influential.
- Control: `--bb-weight` (bonus is `bb_weight * log1p(freq)`).

#### 2) Dynamic branch entropy

- Reason: `branch-entropy(H=...)`
- Intuition: branches with taken-rate near 50% ($H \approx 1$) are more “decision-like”.
- Computation: from the *raw trace* by comparing `next_pc` to branch target/fallthrough.
- Controls:
  - `--branch-entropy-weight`
  - `--branch-entropy-min-samples`

#### 3) Branch operand last-definition targeting

- Reason: `branch-operand-last-def`
- Intuition: instead of faulting the branch operand at the branch, fault the **most recent writer** of that operand (within a lookback window).
- Controls:
  - enabled by default, disable with `--no-branch-last-def`
  - `--branch-def-lookback`
  - `--branch-def-weight`

#### 4) Dominator / Post-dominator (dynamic CFG)

- Reasons: `dominator(size=...)`, `postdominator(size=...)`
- What it is: dominators/post-dominators computed on a **dynamic CFG** built from observed PC→nextPC transitions.
- Important limitation: this is **not** a full static CFG; it reflects only edges that occur in the trace.
- Controls:
  - `--dom-weight` (0 disables)
  - `--postdom-weight` (0 disables)
  - `--dom-max-nodes` safety limit (skip analysis if the observed CFG is too large)

Example enabling both:

```bash
python3 tooling/registerFaultFinderV3.py \
  --elf image/verifypin_0 \
  --trace test_run/m5out_golden_success/instance_0/trace \
  --dom-weight 0.25 \
  --postdom-weight 0.25 \
  --out ranked_v3_dom.json
```

---

## NOP / Instruction-skip metadata (optional)

Enable metadata:

```bash
--nop-info
```

Enable a scoring bonus for NOP-skippable instructions:

```bash
--nop-weight 2.0 --nop-model exact --nop-max-bits 6
```

### Models

- `exact`: the XOR `diff_mask` must be one single consecutive run of 1s with length ≤ `k`
- `window`: all differing bits fit within a window of length ≤ `k`
- `popcount`: number of differing bits ≤ `k`

### `--nop-stats` (diagnostics)

Print overlap stats between:

- `.text` instructions
- executed PCs resolved in `.text`
- candidate PCs

under the chosen `(nop-model, k)`.

---

## Multi-injection planning (`--multi-inj`)

If `--multi-inj` is enabled, V3 will split the NOP `xor_mask` into the minimal number of 1-bit runs and generate a compact **plan** under `nop.multi_inj`.

Notes:

- This is a *planning/export* feature.
- The current runner typically executes **one fault per simulation**; applying multiple faults at the same tick would require runner/injector support.

Current `nop.multi_inj` format is intentionally compact:

- `tick_start`, `base_address`, `mem_size`, `min_faults` appear once
- each element in `faults[]` contains:
  - `insn_bit_range`: string like `"[a, b]"`
  - `byte_offset`: offset from `base_address`
  - `bit_index`, `num_bits`

To reconstruct a concrete memory address for a sub-fault:

`mem_address = base_address + byte_offset`


---

## Useful extraction commands

Register fault file:

```bash
jq -r '.[].fault.fault_string' ranked_v3.json > fault_register_v3.txt
```

Memory multi-injection faults:

```bash
# Compact plan extraction (one line per sub-fault):
jq -r '.[] | select(.nop.multi_inj!=null) | .nop.multi_inj as $m | $m.faults[] | "tick=\($m.tick_start) base=\($m.base_address) +\(.byte_offset) bit=\(.bit_index) n=\(.num_bits) range=\(.insn_bit_range)"' ranked_v3.json
```

---

## Full-feature example (all capabilities enabled)

This command enables (where applicable): two-trace divergence, branch entropy, BB hotness, branch last-def targeting, dominator/post-dominator bonuses, NOP metadata + NOP scoring, multi-injection planning, NOP overlap stats, and instruction semantic flips.

```bash
python3 tooling/registerFaultFinderV3.py \
  --elf image/verifypin_0 \
  --trace test_run/m5out_golden_success/instance_0/trace \
  --trace2 test_run/m5out_boot_success/instance_0/trace \
  --out ranked_v3_full.json \
  --topk 500 \
  --lookahead 64 \
  --div-window 512 \
  --include-x0 \
  --debug \
  --bb-weight 0.25 \
  --branch-entropy-weight 1.0 \
  --branch-entropy-min-samples 16 \
  --branch-def-lookback 256 \
  --branch-def-weight 2.5 \
  --dom-weight 0.25 \
  --postdom-weight 0.25 \
  --dom-max-nodes 20000 \
  --nop-info \
  --nop-model exact \
  --nop-max-bits 6 \
  --nop-weight 2.0 \
  --multi-inj \
  --nop-stats \
  --flip-instruction \
  --flip-model popcount \
  --flip-max-bits 1 \
  --dedup-pc-reg \
  --other-ticks 2 \
  --mode 1 \
  --first-delay 0 \
  --delay 0 \
  --bit-index 0 \
  --num-bits 1
```

---

## Flags (brief reference)

- `--elf PATH`: input RISC-V ELF used to parse `.text` and resolve PCs.
- `--trace PATH`: exec-like trace (tick + PC per executed instruction).
- `--trace2 PATH`: optional second trace; enables divergence-window scoring.

- `--out PATH`: output JSON path.
- `--topk N`: keep only the top N ranked entries.
- `--lookahead N`: window (in executed instructions) for write-before-use.
- `--div-window N`: size of the pre-divergence window rewarded with `near-divergence`.
- `--include-x0`: allow `x0` to be targeted (default: excluded).
- `--debug`: print quick decode/scoring counters.

- `--bb-weight W`: weight for basic-block hotness bonus (`log1p(freq)`); `0` disables.
- `--branch-entropy-weight W`: weight for branch entropy bonus; `0` disables.
- `--branch-entropy-min-samples N`: minimum samples to compute entropy for a branch PC.

- `--no-branch-last-def`: disable emitting candidates at the last definition of branch operands.
- `--branch-def-lookback N`: max backward distance (events) to find operand last-def.
- `--branch-def-weight W`: score bonus for the last-def candidate.

- `--dom-weight W`: weight for dynamic dominator subtree-size bonus; `0` disables.
- `--postdom-weight W`: weight for dynamic post-dominator subtree-size bonus; `0` disables.
- `--dom-max-nodes N`: skip (post)dom analysis if the observed dynamic CFG has more than N nodes.

- `--nop-model {exact,window,popcount}`: model for NOP feasibility.
- `--nop-weight W`: bonus for candidates whose instruction is NOP-skippable; `0` disables.
- `--nop-max-bits K`: bit budget for the chosen NOP model.
- `--nop-info`: include the `nop` metadata object in the JSON.
- `--multi-inj`: add `nop.multi_inj` planning (implies `--nop-info`).
- `--nop-stats`: print NOP overlap diagnostics.

- `--flip-instruction`: include `flip` transformations and add a security-relevant score bonus when feasible.
- `--flip-model {exact,window,popcount}`: model for flip feasibility.
- `--flip-max-bits K`: bit budget for instruction flips.

- `--dedup-pc-reg`: group by `(pc, reg)` (default behavior) and keep the best tick.
- `--no-dedup-pc-reg`: disable grouping; keep tick-level candidates.
- `--other-ticks N`: number of alternative ticks stored per `(pc,reg)` group.

- `--mode N`: injector mode field used in emitted fault strings (framework-specific).
- `--first-delay N`: injector first-delay field in emitted fault strings.
- `--delay N`: injector delay field in emitted fault strings.
- `--bit-index N`: consecutive bit start index (register fault default parameters).
- `--num-bits N`: number of consecutive bits to flip (register fault default parameters).

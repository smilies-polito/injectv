# InjectV

Fault injection framework for RISC-V architectures using the gem5 microarchitectural simulator.

Supports **register** and **memory** fault injection in **random** and **precise** campaign modes. An offline preprocessing stage ranks candidate injection points from execution traces and ELF analysis, and generates a ready-to-use fault file for precise campaigns.

---

## Architecture

```
ELF + gem5 trace
       │
       ▼
registerFaultFinderV3.py    ← rank candidates, emit fault file
       │
       ▼
    fault_file              ← grouped injection specs (register + memory)
       │
       ▼
campaign_manager.py         ← orchestrate parallel gem5 runs
       │
       ▼
restore_and_run.py          ← per-run gem5 config, attaches injector
       │
       ▼
attack_parser_correct.py    ← classify each run's outcome
       │
       ▼
campaign_summary.json + statistics.json
```

Two gem5 SimObjects handle the actual injection:

- **`FaultInjector`** — flips bits in a CPU register file at a scheduled tick
- **`MemFaultInjector`** — flips bits in physical memory via `physProxy` at a scheduled tick

Both support mode 0 (random target from a range/class) and mode 1 (precise target from a fault file). See [MEMORY_FAULT_INJECTION.md](MEMORY_FAULT_INJECTION.md) for a deep dive on the memory injector.

---

## Prerequisites

- gem5 built for RISC-V: `gem5/build/RISCV/gem5.opt`
- Python 3 with `pyelftools`: `pip install pyelftools`
- A RISC-V disk image, kernel (`vmlinux`), and OpenSBI firmware (`fw_jump.elf`)

---

## Workflow

### Step 1 — Boot and save checkpoint

Boots the disk image with an ATOMIC CPU and saves a checkpoint just after the workload is ready to run. Subsequent fault-injection runs restore from here, skipping the boot entirely.

```bash
python3 runner/campaign_manager.py prepare \
  --gem5 ./gem5/build/RISCV/gem5.opt \
  --opensbi ./image/fw_jump.elf \
  --disk ./image/riscv_disk \
  --kernel ./image/vmlinux \
  --checkpoint-dir test_run/boot_checkpoint \
  --outdir test_run/m5out_boot
```

### Step 2 — Golden run

Runs the workload without any fault to establish a baseline timing and terminal output. The `baseline.json` written to `--outdir` is required by subsequent campaign runs to derive per-run timeouts.

Run without trace (faster, for timing baseline only):
```bash
python3 runner/campaign_manager.py golden \
  --gem5 ./gem5/build/RISCV/gem5.opt \
  --opensbi ./image/fw_jump.elf \
  --disk ./image/riscv_disk \
  --kernel ./image/vmlinux \
  --checkpoint-dir test_run/boot_checkpoint \
  --outdir test_run/m5out_golden
```

Run with MMU-aware trace (required for preprocessing with physical address resolution):
```bash
python3 runner/campaign_manager.py golden \
  --gem5 ./gem5/build/RISCV/gem5.opt \
  --opensbi ./image/fw_jump.elf \
  --disk ./image/riscv_disk \
  --kernel ./image/vmlinux \
  --checkpoint-dir test_run/boot_checkpoint \
  --outdir test_run/m5out_golden \
  --gem5-debug-flags "TLBVerbose,MMU" \
  --gem5-debug-file trace
```

The combined execution + MMU trace is written to `test_run/m5out_golden/instance_0/trace`.

### Step 3 — Preprocessing

Analyzes the ELF and execution trace to rank candidate injection points by security relevance and generate a fault file.

```bash
python3 tooling/registerFaultFinderV3.py \
  --elf image/vmlinux \
  --trace test_run/m5out_golden/instance_0/trace \
  --out ranked_CIP.json \
  --gen-faults \
  --faults-out fault_file \
  --tick-advance 100000
```

Produces:
- `ranked_CIP.json` — scored candidate list (register targets, ticks, PC, physical address when MMU trace is present)
- `fault_file` — grouped injection specs ready for a precise campaign

When the trace contains MMU translation lines (`TLBVerbose,MMU`), `physical_address` is auto-extracted per candidate and memory fault lines are included in the fault file. Without them, only register fault lines are emitted.

Tick anticipation is applied to each candidate:
```
tick_injected = max(0, tick_candidate − tick_advance)
```

See [Preprocessing options](#preprocessing-options) for the full flag reference.

### Step 4 — Run a campaign

All campaign runs require `--golden-outdir` pointing to a completed golden run (for the timeout baseline).

#### Random register campaign

Faults are generated at random registers and ticks drawn from the configured window:

```bash
python3 runner/campaign_manager.py random \
  --gem5 ./gem5/build/RISCV/gem5.opt \
  --opensbi ./image/fw_jump.elf \
  --disk ./image/riscv_disk \
  --kernel ./image/vmlinux \
  --checkpoint-dir test_run/boot_checkpoint \
  --golden-outdir test_run/m5out_golden \
  --tick-start 641434903000 \
  --num-faults 8 --first-delay 100 --delay 2000 --num-bits 1 \
  --num-sims 400 --parallel 3 \
  --outdir-prefix test_run/random_run \
  --seed 123456789
```

`--seed` makes the parameter generation reproducible. Each simulation uses `seed + i` so runs are independent but deterministic.

> **Memory note:** each gem5 simulation can require up to 8 GB of RAM. Set `--parallel` accordingly.

#### Random memory campaign

Adding `--mem-addr-start` and `--mem-addr-end` switches the random campaign to memory injection. The end address is exclusive:

```bash
python3 runner/campaign_manager.py random \
  --gem5 ./gem5/build/RISCV/gem5.opt \
  --opensbi ./image/fw_jump.elf \
  --disk ./image/riscv_disk \
  --kernel ./image/vmlinux \
  --checkpoint-dir test_run/boot_checkpoint \
  --golden-outdir test_run/m5out_golden \
  --tick-start 641434903000 \
  --num-faults 8 --first-delay 100 --delay 2000 --num-bits 1 \
  --mem-addr-start 0x80000000 --mem-addr-end 0x80200000 \
  --num-sims 400 --parallel 3 \
  --outdir-prefix test_run/random_mem \
  --seed 123456789
```

#### Precise campaign

Runs each fault specification from the preprocessed fault file exactly as defined:

```bash
python3 runner/campaign_manager.py precise \
  --gem5 ./gem5/build/RISCV/gem5.opt \
  --opensbi ./image/fw_jump.elf \
  --disk ./image/riscv_disk \
  --kernel ./image/vmlinux \
  --checkpoint-dir test_run/boot_checkpoint \
  --golden-outdir test_run/m5out_golden \
  --fault-list-file ./fault_file \
  --parallel 3 \
  --outdir-prefix test_run/precise_run
```

The fault file may contain register faults, memory faults, or both in the same file.

### Step 5 — Analyse results

```bash
python3 tooling/classify_campaign_summary.py \
  test_run/random_run/campaign_summary.json \
  --write
```

Reclassifies outcomes using the full VerifyPIN countermeasure logic and prints per-type counts. `--write` saves `campaign_outcomes.json` (tick, target, outcome per run) next to the input file.

Also accepts a directory to scan recursively for all `campaign_summary.json` files:
```bash
python3 tooling/classify_campaign_summary.py test_run/ --write
```

---

## Fault file format

The fault file contains blocks grouped by preprocessing candidate:

```
#<candidate_id>
<register_fault_line>
<memory_fault_line>
```

**Register fault line** — 7 comma-separated fields:
```
mode, first_delay, tick_start, delay, reg_target, bit_index, num_bits
1,0,641522375000,0,x12,0,1
```

**Memory fault line** — prefix `M`, 8 fields (7th is optional, defaults to 4):
```
M mode, first_delay, tick_start, delay, address, bit_index, num_bits, mem_size
M1,0,641522375000,0,0x80010000,0,1,4
```

Memory addresses are physical by default. Prefix with `v` for guest virtual (translated via the CPU MMU at injection time), or `p` to make physical explicit:
```
M1,0,...,v0x107fc,0,1,4    ← virtual address
M1,0,...,0x80010000,0,1,4  ← physical address (default)
```

Lines beginning with `#` are comments and are ignored by the parser. The `R` prefix on register lines is accepted but optional.

---

## Outcome classification

| Outcome | Meaning |
|---|---|
| `SUCCESS` | Fault altered program behaviour (authentication bypassed, counter reset, etc.) |
| `NO_EFFECT` | Run completed normally, output identical to golden |
| `CRASH` | Kernel panic, Oops, or exception detected in terminal output |
| `TIMEOUT` | Run exceeded 2× golden-run wall time |
| `HANG` | No terminal output file produced |
| `UNKNOWN` | Terminal output present but did not match any known pattern |

The canonical golden output for VerifyPIN is:
```
[@] g_countermeasure = 0, g_authenticated = 0, g_ptc = 2
```
Any deviation from this (different `g_authenticated`, `g_ptc = 3`, `g_countermeasure = 1`, etc.) is classified as `SUCCESS`.

VerifyPIN v4 uses hardened booleans: `g_authenticated` is printed in hex (`aa` = TRUE, `55` = FALSE).

---

## Preprocessing options

`tooling/registerFaultFinderV3.py` — full flag reference:

| Flag | Default | Description |
|---|---|---|
| `--elf` | required | RISC-V ELF binary |
| `--trace` | required | gem5 execution trace (exec-only or mixed exec+MMU) |
| `--trace2` | — | Second trace for divergence-bonus scoring |
| `--translate` | auto | Override VA→PA log path (default: auto-detect from `--trace`) |
| `--out` | `ranked_injection_points.json` | Output JSON path |
| `--topk` | 500 | Maximum candidates to emit |
| `--lookahead` | 64 | Write-before-use window (instructions) |
| `--div-window` | 512 | Instructions before divergence that receive near-divergence bonus |
| `--tick-advance` | 100000 | Ticks subtracted from each candidate tick in the fault file |
| `--bb-weight` | 0.25 | Bonus weight for basic-block hotness (`log1p(freq)`) |
| `--branch-entropy-weight` | 1.0 | Bonus weight for branch Shannon entropy |
| `--branch-def-weight` | 2.5 | Bonus for injecting at the last definition of a branch operand |
| `--branch-def-lookback` | 256 | Max instructions back to search for a branch operand definition |
| `--dom-weight` | 0.0 | Bonus weight for dominator subtree size (0 = disabled) |
| `--postdom-weight` | 0.0 | Bonus weight for post-dominator subtree size (0 = disabled) |
| `--nop-model` | `exact` | NOP feasibility model: `exact` / `window` / `popcount` |
| `--nop-max-bits` | 0 | Bit budget for NOP conversion (0 = disabled) |
| `--nop-weight` | 0.0 | Score bonus for NOP-skippable instructions |
| `--nop-info` | off | Attach NOP metadata to each output candidate |
| `--multi-inj` | off | Decompose NOP diff mask into minimal consecutive-bit faults |
| `--flip-instruction` | off | Score and emit semantic instruction flips (e.g. `beq↔bne`, `add↔sub`) |
| `--flip-model` | `popcount` | Flip feasibility model: `exact` / `window` / `popcount` |
| `--flip-max-bits` | 1 | Bit budget for flip feasibility |
| `--dedup-pc-reg` | on | Deduplicate by `(pc, reg)`, keep best tick + up to 2 extras |
| `--other-ticks` | 2 | Extra ticks stored per `(pc, reg)` group |
| `--gen-faults` | off | Generate a grouped fault file from ranked output |
| `--faults-out` | `<out>.faults` | Fault file output path |
| `--debug` | off | Print candidate statistics after ranking |
| `--nop-stats` | off | Print NOP feasibility coverage over `.text` and executed PCs |

**Candidate JSON fields:**

| Field | Description |
|---|---|
| `candidate` | Rank index (1-based) |
| `fault` | Fault parameters (`mode`, `tick_start`, `reg_target`, `bit_index`, etc.) |
| `pc` | Instruction address (hex) |
| `physical_address` | Physical address of the instruction (only when MMU trace present) |
| `score` | Composite ranking score |
| `reasons` | List of scoring signals that contributed to this candidate |
| `other_ticks` | Up to 2 alternative observed ticks for the same `(pc, reg)` |
| `nop` | NOP-skippability metadata (with `--nop-info`) |
| `flip` | Feasible semantic flip variants (with `--flip-instruction`) |

---

## Tooling reference

| Script | Description |
|---|---|
| `runner/campaign_manager.py` | Main entry point — all four modes (`prepare`, `golden`, `random`, `precise`) |
| `runner/restore_and_run.py` | Per-instance gem5 script — restores checkpoint and attaches fault injector |
| `runner/boot_and_ckpt.py` | Boot-phase gem5 script — boots disk image and saves checkpoint |
| `runner/attack_parser_correct.py` | Outcome classifier — reads terminal output and returns outcome + details |
| `tooling/registerFaultFinderV3.py` | Preprocessing — ranks candidates and generates fault files |
| `tooling/classify_campaign_summary.py` | Post-processing — reclassifies `campaign_summary.json` outcomes |
| `tooling/va2pa_lookup.py` | Searches a gem5 MMU log for VA→PA mappings by address, range, or prefix |
| `tooling/build_and_make_verifypin_disks.sh` | Builds all VerifyPIN disk image variants (v0–v7) |
| `all_runs_v1_ver_end.sh` | Batch script that runs all VerifyPIN variant campaigns sequentially |

---

## Output files

| File | Written by | Contents |
|---|---|---|
| `test_run/boot_checkpoint/` | `prepare` | gem5 checkpoint directory |
| `test_run/m5out_golden/baseline.json` | `golden` | `{"rc": ..., "elapsed": ...}` — baseline timing |
| `test_run/m5out_golden/instance_0/trace` | `golden --gem5-debug-flags` | Combined exec + MMU trace |
| `<outdir-prefix>/campaign_summary.json` | `random` / `precise` | Per-run outcomes, fault args, and log excerpts |
| `<outdir-prefix>/statistics.json` | `random` / `precise` | Aggregated outcome counts and register distributions |
| `<outdir-prefix>/campaign_outcomes.json` | `classify_campaign_summary.py --write` | Compact per-run `(tick, target, outcome)` |
| `ranked_CIP.json` | `registerFaultFinderV3.py` | Full ranked candidate list |
| `fault_file` | `registerFaultFinderV3.py --gen-faults` | Grouped fault strings for precise campaigns |
| `instance_N/gem5_output.log` | each run | Combined stdout + stderr of that gem5 instance |
| `instance_N/board.platform.terminal` | gem5 | Guest terminal output |
| `instance_N/trace.diff` | `--diff-trace` | Instruction-level diff vs. golden trace |

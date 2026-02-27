# Preprocessing V3 Guide (registerFaultFinderV3.py)

This is the canonical documentation for `tooling/registerFaultFinderV3.py`.

## Overview

The script ranks RISC-V fault candidates from:

- ELF (`--elf`)
- main trace (`--trace`)
- optional comparison trace (`--trace2`)

It outputs ranked register-fault candidates and can generate a grouped fault file.

## 1) Trace compatibility

`--trace` supports both:

1. Exec-only traces
2. Mixed traces with instruction lines and MMU translation lines (e.g. `translate(vaddr=..., paddr=...)`)

Behavior:

- If translation lines exist, VA→PA is auto-extracted and `physical_address` is added.
- If translation lines do not exist, ranking still works and `physical_address` is omitted.
- Optional override: `--translate <file>`.

## 2) Generate translation-aware golden trace

```bash
python3 runner/campaign_manager.py golden \
  --checkpoint-dir test_run/boot_checkpoint_v0 \
  --opensbi ./image/fw_jump.elf \
  --disk ./image/riscv_disk_pin_0 \
  --kernel ./image/vmlinux \
  --gem5 ./gem5/build/RISCV/gem5.opt \
  --outdir test_run/m5out_golden_v0 \
  --gem5-debug-flags "TLBVerbose,MMU" \
  --gem5-debug-file trace
```

Produced trace:

- `test_run/m5out_golden_v0/instance_0/trace`

Use that file directly with `--trace`.

## 3) Dependencies

- Python 3
- `pyelftools`

Install:

```bash
pip install pyelftools
```

## 4) Quick start

Minimal run:

```bash
python3 tooling/registerFaultFinderV3.py \
  --elf image/vmlinux \
  --trace test_run/m5out_golden_v0/instance_0/trace \
  --out ranked_CIP_v0.json
```

With divergence bonus:

```bash
python3 tooling/registerFaultFinderV3.py \
  --elf image/vmlinux \
  --trace test_run/m5out_golden_v0/instance_0/trace \
  --trace2 test_run/m5out_boot_v0/instance_0/trace \
  --out ranked_CIP_v0.json
```

## 5) Output JSON fields

Main fields per candidate:

- `candidate`
- `fault`
- `pc`
- `physical_address` (only when translation data exists)
- `score`
- `reasons`
- `other_ticks`
- optional `nop`
- optional `flip`

`physical_address` is emitted immediately below `pc`.

## 6) Fault-file generation

Enable:

- `--gen-faults`

Optional:

- `--faults-out <path>` (default: `<out>.faults`)
- `--tick-advance <N>` (default `100000`)

Tick anticipation:

$$
tick_{gen} = \max(0, tick_{candidate} - tick_{advance})
$$

Output format:

```text
#<candidate_number>
<fault_string_1>
<fault_string_2>
...
```

## 7) Memory-fault generation rules

Register fault lines are always generated.

Memory fault lines are generated only when:

- `physical_address` is available
- a valid memory transform is derivable

NOP-derived memory lines are emitted only for exact single-run cases:

- `nop.model == exact`
- `nop.possible == true`
- valid `nop.exact_run.start_bit` and `nop.exact_run.run_len`

NOP multi-run decomposition remains informational in JSON and is not emitted to fault files.

Flip-derived memory faults are emitted from available flip masks (`--flip-instruction`).

## 8) Full example

```bash
python3 tooling/registerFaultFinderV3.py \
  --elf image/vmlinux \
  --trace test_run/m5out_golden_v0/instance_0/trace_fail \
  --trace2 test_run/m5out_golden_v0/instance_0/trace_success \
  --out ranked_CIP_v0.json \
  --topk 5000 \
  --lookahead 64 \
  --div-window 512 \
  --debug \
  --bb-weight 0.25 \
  --branch-entropy-weight 1.0 \
  --branch-entropy-min-samples 16 \
  --branch-def-lookback 256 \
  --branch-def-weight 2.5 \
  --dom-weight 0.2 \
  --postdom-weight 0.2 \
  --dom-max-nodes 20000 \
  --nop-model exact \
  --nop-weight 1.0 \
  --nop-max-bits 8 \
  --nop-info \
  --multi-inj \
  --nop-stats \
  --flip-instruction \
  --flip-model exact \
  --flip-max-bits 1 \
  --dedup-pc-reg \
  --other-ticks 2 \
  --mode 1 \
  --first-delay 0 \
  --delay 0 \
  --bit-index 0 \
  --num-bits 1 \
  --gen-faults \
  --faults-out candidateFaults \
  --tick-advance 100000
```



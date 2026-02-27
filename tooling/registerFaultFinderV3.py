#!/usr/bin/env python3
"""
Ranked Injection Point Preprocessing (RISC-V, gem5 traces)

Flow implemented:
  1) Extract candidates from (trace + ELF/.text)
  2) Border-branch expansion (branch has an unvisited successor)
  3) Write-before-use (writes that get used soon)
  4) Optional 2-trace divergence bonus (does NOT exclude other candidates)

NEW IN THIS VERSION:
  - Default deduplication by (pc, reg_target):
      * keep the highest-score tick as tick_start
      * store up to 2 additional ticks in "other_ticks"
  - Can disable dedup with --no-dedup-pc-reg
  - Quick debug stats

Notes:
  - Minimal/robust: decodes only RISC-V 32-bit BRANCH (opcode 0x63) + common rd/srcs.
  - RVC (16-bit) is parsed for length, plus minimal *source register* decoding
    to make write-before-use effective on compressed-heavy binaries.

Dependencies:
  pip install pyelftools
"""

import argparse
import bisect
import json
import re
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from elftools.elf.elffile import ELFFile


# -----------------------------
# Optional: instruction-skip (NOP) feasibility
# -----------------------------

NOP32 = 0x00000013  # addi x0, x0, 0
NOP16 = 0x0001      # c.nop


# -----------------------------
# Optional: instruction flip (same operands, different semantics)
# -----------------------------

BIT_F3_LSB_32 = 12  # LSB of funct3 for 32-bit insns
BIT_F3_MSB_32 = 14
BIT_ARITH_32 = 30   # distinguishes add/sub, srl/sra, srli/srai, ...


def _fmt_hex(enc: int, width_bits: int) -> str:
    if width_bits == 32:
        return f"0x{enc & 0xFFFFFFFF:08x}"
    if width_bits == 16:
        return f"0x{enc & 0xFFFF:04x}"
    return hex(enc)


def _funct3(enc: int) -> int:
    return (enc >> 12) & 0x7


def _funct7(enc: int) -> int:
    return (enc >> 25) & 0x7F


def _bit(enc: int, b: int) -> int:
    return (enc >> b) & 0x1


def _rvc_funct3(enc16: int) -> int:
    return (enc16 >> 13) & 0x7


def _rvc_quadrant(enc16: int) -> int:
    return enc16 & 0x3


def flip_variants(enc: int, size_bytes: int) -> List[Dict]:
    """Return semantic-preserving-operand flip variants for a given instruction encoding.

    Each variant keeps the instruction format and operand fields (rd/rs1/rs2/imm locations)
    the same, and only toggles function selector bits to change semantics.

    Output items include:
      - kind: stable category name
      - desc: short mnemonic-ish description
      - new_enc: new integer encoding
      - weight: ranking weight (security relevance)
    """
    out: List[Dict] = []

    if size_bytes == 4:
        enc32 = enc & 0xFFFFFFFF
        op = opcode32(enc32)
        f3 = _funct3(enc32)
        f7 = _funct7(enc32)

        # 1) Conditional branch inversion (very security relevant)
        # beq<->bne, blt<->bge, bltu<->bgeu
        if op == 0x63:
            inv = {
                0b000: 0b001,
                0b001: 0b000,
                0b100: 0b101,
                0b101: 0b100,
                0b110: 0b111,
                0b111: 0b110,
            }.get(f3)
            name = {
                0b000: "beq",
                0b001: "bne",
                0b100: "blt",
                0b101: "bge",
                0b110: "bltu",
                0b111: "bgeu",
            }.get(f3)
            inv_name = {
                0b000: "bne",
                0b001: "beq",
                0b100: "bge",
                0b101: "blt",
                0b110: "bgeu",
                0b111: "bltu",
            }.get(f3)
            if inv is not None and name and inv_name:
                new_enc = (enc32 & ~(0x7 << 12)) | (inv << 12)
                out.append({
                    "kind": "branch-invert",
                    "desc": f"{name} <-> {inv_name}",
                    "new_enc": new_enc,
                    "weight": 10.0,
                })

        # 2) OP (R-type): add<->sub and srl<->sra are single-bit toggles (bit 30)
        if op == 0x33:
            if f3 == 0b000 and f7 in (0x00, 0x20):
                base = "add" if f7 == 0x00 else "sub"
                other = "sub" if base == "add" else "add"
                out.append({
                    "kind": "alu-addsub",
                    "desc": f"{base} <-> {other}",
                    "new_enc": enc32 ^ (1 << BIT_ARITH_32),
                    "weight": 5.0,
                })
            if f3 == 0b101 and f7 in (0x00, 0x20):
                base = "srl" if f7 == 0x00 else "sra"
                other = "sra" if base == "srl" else "srl"
                out.append({
                    "kind": "alu-srlsra",
                    "desc": f"{base} <-> {other}",
                    "new_enc": enc32 ^ (1 << BIT_ARITH_32),
                    "weight": 4.0,
                })
            if f3 in (0b010, 0b011) and f7 == 0x00:
                base = "slt" if f3 == 0b010 else "sltu"
                other = "sltu" if base == "slt" else "slt"
                out.append({
                    "kind": "alu-slt-sltu",
                    "desc": f"{base} <-> {other}",
                    "new_enc": enc32 ^ (1 << BIT_F3_LSB_32),
                    "weight": 3.0,
                })

        # 3) OP-IMM (I-type): srli<->srai is a single-bit toggle (bit 30)
        if op == 0x13:
            if f3 == 0b101:
                # Shift-immediate encodes SRLI/SRAI with imm[11:5] == 0x00/0x20.
                # We guard to avoid generating illegal encodings for non-shift cases.
                if ((enc32 >> 25) & 0x7F) in (0x00, 0x20):
                    base = "srli" if _bit(enc32, BIT_ARITH_32) == 0 else "srai"
                    other = "srai" if base == "srli" else "srli"
                    out.append({
                        "kind": "alu-srli-srai",
                        "desc": f"{base} <-> {other}",
                        "new_enc": enc32 ^ (1 << BIT_ARITH_32),
                        "weight": 4.0,
                    })
            if f3 in (0b010, 0b011):
                base = "slti" if f3 == 0b010 else "sltiu"
                other = "sltiu" if base == "slti" else "slti"
                out.append({
                    "kind": "alu-slti-sltiu",
                    "desc": f"{base} <-> {other}",
                    "new_enc": enc32 ^ (1 << BIT_F3_LSB_32),
                    "weight": 2.0,
                })

        # 4) LOAD: signed<->unsigned byte/halfword (often security relevant)
        if op == 0x03:
            if f3 in (0b000, 0b100):
                base = "lb" if f3 == 0b000 else "lbu"
                other = "lbu" if base == "lb" else "lb"
                out.append({
                    "kind": "load-lb-lbu",
                    "desc": f"{base} <-> {other}",
                    "new_enc": enc32 ^ (1 << BIT_F3_MSB_32),
                    "weight": 3.0,
                })
            if f3 in (0b001, 0b101):
                base = "lh" if f3 == 0b001 else "lhu"
                other = "lhu" if base == "lh" else "lh"
                out.append({
                    "kind": "load-lh-lhu",
                    "desc": f"{base} <-> {other}",
                    "new_enc": enc32 ^ (1 << BIT_F3_MSB_32),
                    "weight": 3.0,
                })

        # 5) SYSTEM/CSR: csrrs<->csrrc and csrrsi<->csrrci (very security relevant)
        if op == 0x73:
            if f3 in (0b010, 0b011):
                base = "csrrs" if f3 == 0b010 else "csrrc"
                other = "csrrc" if base == "csrrs" else "csrrs"
                out.append({
                    "kind": "csr-csrrs-csrrc",
                    "desc": f"{base} <-> {other}",
                    "new_enc": enc32 ^ (1 << BIT_F3_LSB_32),
                    "weight": 6.0,
                })
            if f3 in (0b110, 0b111):
                base = "csrrsi" if f3 == 0b110 else "csrrci"
                other = "csrrci" if base == "csrrsi" else "csrrsi"
                out.append({
                    "kind": "csr-csrrsi-csrrci",
                    "desc": f"{base} <-> {other}",
                    "new_enc": enc32 ^ (1 << BIT_F3_LSB_32),
                    "weight": 6.0,
                })

        return out

    if size_bytes == 2:
        enc16 = enc & 0xFFFF
        q = _rvc_quadrant(enc16)
        f3 = _rvc_funct3(enc16)

        # RVC branch inversion: c.beqz <-> c.bnez (Q1, funct3 110/111)
        if q == 0b01 and f3 in (0b110, 0b111):
            base = "c.beqz" if f3 == 0b110 else "c.bnez"
            other = "c.bnez" if base == "c.beqz" else "c.beqz"
            out.append({
                "kind": "cbranch-invert",
                "desc": f"{base} <-> {other}",
                "new_enc": enc16 ^ (1 << 13),  # LSB of funct3 in RVC is bit 13
                "weight": 8.0,
            })

        return out

    return out


def flip_feasibility(enc: int, size_bytes: int, model: str, k: int) -> List[Dict]:
    """Compute feasible flip variants + masks under a bitflip model/budget."""
    if size_bytes == 4:
        width = 32
        fmt_bits = 32
        enc0 = enc & 0xFFFFFFFF
    elif size_bytes == 2:
        width = 16
        fmt_bits = 16
        enc0 = enc & 0xFFFF
    else:
        return []

    variants = flip_variants(enc0, size_bytes)
    out: List[Dict] = []
    for v in variants:
        enc1 = int(v["new_enc"]) & ((1 << width) - 1)
        mask = (enc0 ^ enc1) & ((1 << width) - 1)

        run = consecutive_ones_run(mask, width)
        win_start, win_len = cover_window(mask, width)
        pop = int(mask.bit_count())

        if mask == 0:
            possible = True
        elif k <= 0:
            possible = False
        elif model == "exact":
            possible = (run is not None) and (run[1] <= k)
        elif model == "window":
            possible = win_len <= k
        elif model == "popcount":
            possible = pop <= k
        else:
            raise ValueError(f"Unknown flip model: {model}")

        out.append({
            "possible": possible,
            "model": model,
            "k": k,
            "insn_size_bytes": size_bytes,
            "kind": v.get("kind"),
            "desc": v.get("desc"),
            "weight": float(v.get("weight", 0.0)),
            "original": _fmt_hex(enc0, fmt_bits),
            "new": _fmt_hex(enc1, fmt_bits),
            "mask": _fmt_hex(mask, fmt_bits),
            "width_bits": width,
            "exact_run": {
                "start_bit": run[0] if run else None,
                "run_len": run[1] if run else None,
            },
            "window": {
                "start_bit": win_start,
                "window_len": win_len,
            },
            "popcount": pop,
        })

    return out


def consecutive_ones_run(mask: int, width: int) -> Optional[Tuple[int, int]]:
    """Return (start_bit, run_len) if mask is a single run of 1s within width.

    Accepts mask==0 as (0,0).
    """
    if mask == 0:
        return (0, 0)
    mask &= (1 << width) - 1
    start = (mask & -mask).bit_length() - 1
    shifted = mask >> start
    run_len = shifted.bit_length()
    if run_len == 0:
        return None
    if shifted != (1 << run_len) - 1:
        return None
    if start + run_len > width:
        return None
    return (start, run_len)


def cover_window(mask: int, width: int) -> Tuple[int, int]:
    """Smallest consecutive bit-window covering all 1-bits of mask.

    Returns (start_bit, window_len). For mask==0 returns (0,0).
    """
    if mask == 0:
        return (0, 0)
    mask &= (1 << width) - 1
    start = (mask & -mask).bit_length() - 1
    end = mask.bit_length() - 1
    return (start, end - start + 1)


def ones_runs(mask: int, width: int) -> List[Tuple[int, int]]:
    """Return list of (start_bit, run_len) for each run of 1s in mask (LSB=bit0).

    This is the minimal number of consecutive-bit flip operations needed to realize the mask
    *exactly*, assuming each fault flips a contiguous run of bits and you don't allow
    flipping extra bits.
    """
    mask &= (1 << width) - 1
    out: List[Tuple[int, int]] = []
    i = 0
    while i < width:
        if ((mask >> i) & 1) == 0:
            i += 1
            continue
        start = i
        while i < width and ((mask >> i) & 1) == 1:
            i += 1
        out.append((start, i - start))
    return out


def compute_byte_bit(pc: int, bit_start: int) -> Tuple[int, int]:
    """Map an instruction-relative bit index to (byte_address, bit_in_byte).

    Matches the addressing convention used in tooling/skipFinder_v1.py.
    """
    byte_addr = pc + (bit_start // 8)
    bit_in_byte = bit_start % 8
    return byte_addr, bit_in_byte


def nop_flip_info(enc: int, size_bytes: int, model: str, k: int) -> Optional[Dict]:
    """Return NOP-skippability metadata for an instruction.

    Models:
      - exact: mask must be a single consecutive run of 1s (matches "flip exactly k consecutive bits")
      - window: all differing bits must lie within a window of length <=k (heuristic: allows subset flips)
      - popcount: number of differing bits must be <=k (heuristic: allows arbitrary k-bit flips)

    Returns a dict (or None for unsupported size). Dict always includes computed metrics; `possible`
    depends on the chosen model and k. k<=0 disables conversion unless already NOP.
    """
    if size_bytes == 4:
        target = NOP32
        width = 32
        fmt = "08x"
    elif size_bytes == 2:
        target = NOP16
        width = 16
        fmt = "04x"
        enc &= 0xFFFF
    else:
        return None

    mask = (enc ^ target) & ((1 << width) - 1)
    run = consecutive_ones_run(mask, width)
    win_start, win_len = cover_window(mask, width)
    pop = int(mask.bit_count())

    # Determine feasibility under model.
    if mask == 0:
        possible = True
    elif k <= 0:
        possible = False
    elif model == "exact":
        possible = (run is not None) and (run[1] <= k)
    elif model == "window":
        possible = win_len <= k
    elif model == "popcount":
        possible = pop <= k
    else:
        raise ValueError(f"Unknown NOP model: {model}")

    exact_start = run[0] if run else None
    exact_len = run[1] if run else None
    return {
        "possible": possible,
        "model": model,
        "k": k,
        "insn_size_bytes": size_bytes,
        "original": f"0x{enc:{fmt}}",
        "target": f"0x{target:{fmt}}",
        "diff_mask": f"0x{mask:{fmt}}",
        "width_bits": width,
        "exact_run": {
            "start_bit": exact_start,
            "run_len": exact_len,
        },
        "window": {
            "start_bit": win_start,
            "window_len": win_len,
        },
        "popcount": pop,
    }


def format_nop_meta(
    nop_meta: Dict,
    pc: int,
    tick_start: int,
    multi_inj: Optional[Dict] = None,
) -> Dict:
    """Format/compact NOP metadata for JSON output."""
    out = {
        "possible": bool(nop_meta.get("possible")),
        "model": nop_meta.get("model"),
        "k": nop_meta.get("k"),
        "instruction_size_bytes": nop_meta.get("insn_size_bytes"),
        "original": nop_meta.get("original"),
        "target": nop_meta.get("target"),
        "xor_mask": nop_meta.get("diff_mask"),
        "width_bits": nop_meta.get("width_bits"),
        "exact_run": nop_meta.get("exact_run"),
        "window": nop_meta.get("window"),
        "popcount": nop_meta.get("popcount"),
    }
    if multi_inj is not None:
        out["multi_inj"] = {
            "tick_start": int(tick_start),
            "base_address": f"0x{pc:x}",
            "mem_size": int(multi_inj.get("mem_size", 0)),
            "min_faults": int(multi_inj.get("min_faults", 0)),
            "faults": multi_inj.get("faults", []),
        }
    return out


# -----------------------------
# Data structures
# -----------------------------

@dataclass(frozen=True)
class TextInstr:
    addr: int
    size: int
    enc: int  # little-endian integer


@dataclass
class ExecEvent:
    tick: int
    pc: int
    ins: TextInstr
    opcode32: Optional[int]      # 7-bit opcode for 32-bit insns (None for 16-bit)
    rd: Optional[int]            # destination integer reg if decoded (32-bit only here)
    srcs: Tuple[int, ...]        # source integer regs if decoded
    is_branch: bool              # only for 32-bit BRANCH (opcode 0x63)
    br_rs1: Optional[int]
    br_rs2: Optional[int]
    br_target: Optional[int]
    br_fallthrough: Optional[int]


@dataclass
class Candidate:
    tick: int
    pc: int
    reg: str
    score: float
    reasons: List[str]


# -----------------------------
# Trace parsing
# -----------------------------

# Legacy broad matcher (used only as fallback).
TRACE_RE = re.compile(r"^\s*(\d+):?.*?(0x[0-9a-fA-F]+)")

# Preferred exec-line matcher (robust on mixed logs with MMU translation lines).
# Example matched lines:
#   2600844247000: board.processor.cores.core: T0 : 0xa13da    : beq ...
#   2600844339000: board.processor.cores.core: T0 : 0xa13ba. 0 : amoswap_w[l] ...
# It captures only the architectural PC (before optional micro-op suffix).
EXEC_TRACE_RE = re.compile(
    r"^\s*(\d+):[^\n]*\bT\d+\s*:\s*(0x[0-9a-fA-F]+)(?:\.\s*\d+)?\s*:"
)

# Translation log line (TLBVerbose/MMU), e.g.:
# 6280129:2605146709000: ... translate(vaddr=0x107fc, vpn=0x10, asid=0x1c): 0x1015077fc
TRANSLATE_RE = re.compile(
    r"^\s*(?:(\d+):)?(?:(\d+):)?[^\n]*translate\(vaddr=(0x[0-9a-fA-F]+),[^\n]*asid=(0x[0-9a-fA-F]+)\):\s*(0x[0-9a-fA-F]+)"
)


def parse_translation_log(log_path: Path) -> Dict[int, Dict[str, List]]:
    """Build VA->[(tick, pa, asid)] index from gem5 translation logs.

    Return shape:
      {
        va_int: {
          "ticks": [t0, t1, ...],
          "samples": [(tick, pa_int, asid_int), ...]
        },
        ...
      }
    """
    by_va: Dict[int, List[Tuple[int, int, int]]] = {}

    with log_path.open("r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            m = TRANSLATE_RE.search(line)
            if not m:
                continue

            # In many logs fields are: <seq>:<tick>: ...
            # Fallback to first group if only one prefix exists.
            tick = int(m.group(2) or m.group(1) or 0)
            va = int(m.group(3), 16)
            asid = int(m.group(4), 16)
            pa = int(m.group(5), 16)
            by_va.setdefault(va, []).append((tick, pa, asid))

    out: Dict[int, Dict[str, List]] = {}
    for va, samples in by_va.items():
        samples.sort(key=lambda x: x[0])
        ticks = [s[0] for s in samples]
        out[va] = {"ticks": ticks, "samples": samples}
    return out


def build_fault_file_lines(
    out_list: List[Dict],
    tick_advance: int,
) -> List[str]:
    """Build grouped fault strings from ranked preprocessing output.

    Format:
            #<candidate_number>
      <fault_string_1>
      <fault_string_2>
      ...
    """
    lines: List[str] = []
    lines.append("# Auto-generated fault strings from registerFaultFinderV3")
    lines.append(f"# Tick anticipation applied: -{tick_advance} ticks (clamped at 0)")
    lines.append("# Reason: inject earlier than the observed execution tick to increase pre-fetch/pipeline effect probability")
    lines.append("# Format per block: #<candidate_number> then one fault string per line")
    lines.append("# Memory faults are generated only when physical_address is available and a valid XOR mask is known")
    lines.append("")

    for entry in out_list:
        cand_id = entry.get("candidate", "?")
        lines.append(f"#{cand_id}")

        fault = entry.get("fault", {})
        mode = int(fault.get("mode", 1))
        first_delay = int(fault.get("first_delay", 0))
        tick_start = int(fault.get("tick_start", 0))
        delay = int(fault.get("delay", 0))
        reg_target = str(fault.get("reg_target", ""))
        bit_index = int(fault.get("bit_index", 0))
        num_bits = int(fault.get("num_bits", 1))

        tick_adj = max(0, tick_start - tick_advance)

        # Base register-fault string.
        lines.append(
            f"{mode},{first_delay},{tick_adj},{delay},{reg_target},{bit_index},{num_bits}"
        )

        # Memory fault strings (when craftable):
        # require a physical base address + a known XOR mask.
        pa_str = entry.get("physical_address")
        if pa_str:
            base_addr = int(str(pa_str), 16)

            # 1) From NOP metadata mask:
            #    generate memory faults ONLY when exact single-run injection is available.
            #    Multi-run decomposition is kept informative in candidate JSON, but not emitted here.
            nop = entry.get("nop") or {}
            nop_mask = nop.get("xor_mask")
            nop_size = int(nop.get("instruction_size_bytes", 0) or 0)
            exact_run = nop.get("exact_run") or {}
            er_start = exact_run.get("start_bit")
            er_len = exact_run.get("run_len")
            if (
                nop_mask
                and nop_size > 0
                and nop.get("model") == "exact"
                and bool(nop.get("possible"))
                and er_start is not None
                and er_len is not None
                and int(er_len) > 0
            ):
                start_bit = int(er_start)
                run_len = int(er_len)
                byte_off = start_bit // 8
                bit_in_byte = start_bit % 8
                maddr = base_addr + byte_off
                lines.append(
                    f"# candidate {cand_id}: memory fault from NOP exact_run mask={nop_mask}"
                )
                lines.append(
                    f"M{mode},{first_delay},{tick_adj},{delay},0x{maddr:x},{bit_in_byte},{run_len},{nop_size}"
                )

            # 2) From semantic flip masks (if present)
            flip_list = entry.get("flip") or []
            for flip in flip_list:
                mask_hex = flip.get("mask")
                if not mask_hex:
                    continue
                mask_val = int(str(mask_hex), 16)
                if mask_val == 0:
                    continue

                # Infer instruction width from mask string length.
                h = str(mask_hex).lower().replace("0x", "")
                width_bits = 16 if len(h) <= 4 else 32
                mem_size = 2 if width_bits == 16 else 4
                runs = ones_runs(mask_val, width_bits)
                if not runs:
                    continue

                lines.append(
                    f"# candidate {cand_id}: memory faults from flip {flip.get('flip_kind','unknown')} mask={mask_hex}"
                )
                for start_bit, run_len in runs:
                    byte_off = start_bit // 8
                    bit_in_byte = start_bit % 8
                    maddr = base_addr + byte_off
                    lines.append(
                        f"M{mode},{first_delay},{tick_adj},{delay},0x{maddr:x},{bit_in_byte},{run_len},{mem_size}"
                    )

        lines.append("")

    return lines


def resolve_pa_for_pc_tick(
    pc: int,
    tick: int,
    tr_index: Optional[Dict[int, Dict[str, List]]],
) -> Optional[int]:
    """Resolve PA for a candidate (pc, tick) using nearest translation in time."""
    if not tr_index:
        return None

    bucket = tr_index.get(pc)
    if not bucket:
        return None

    ticks = bucket["ticks"]
    samples = bucket["samples"]
    if not ticks:
        return None

    i = bisect.bisect_left(ticks, tick)
    cand_idx: List[int] = []
    if i < len(ticks):
        cand_idx.append(i)
    if i - 1 >= 0:
        cand_idx.append(i - 1)

    if not cand_idx:
        return None

    best_i = min(cand_idx, key=lambda j: abs(samples[j][0] - tick))
    return int(samples[best_i][1])


def parse_exec_trace(trace_path: Path) -> List[Tuple[int, int]]:
    """Return [(tick, pc), ...] from gem5 traces.

    Supports both:
      - plain exec traces (only instruction lines)
      - mixed debug logs containing MMU translate/lookup lines

    Strategy:
      1) Prefer strict exec-line parsing (`EXEC_TRACE_RE`) to avoid picking
         addresses from non-exec lines (e.g., translate(vaddr=...)).
      2) If no exec lines are found, fall back to legacy broad parsing (`TRACE_RE`).
    """
    exec_out: List[Tuple[int, int]] = []
    fallback_out: List[Tuple[int, int]] = []

    with trace_path.open("r", errors="ignore") as f:
        for line in f:
            m_exec = EXEC_TRACE_RE.search(line)
            if m_exec:
                tick = int(m_exec.group(1))
                pc = int(m_exec.group(2), 16)
                exec_out.append((tick, pc))
                continue

            # Collect fallback only if strict match does not apply.
            m = TRACE_RE.search(line)
            if m:
                tick = int(m.group(1))
                pc = int(m.group(2), 16)
                fallback_out.append((tick, pc))

    return exec_out if exec_out else fallback_out


# -----------------------------
# ELF .text -> instruction map
# -----------------------------

def instr_len_riscv(text_bytes: bytes, i: int) -> int:
    """RISC-V length detection (RVC vs 32-bit) using low 2 bits of first halfword."""
    if i + 2 > len(text_bytes):
        return 0
    hw = int.from_bytes(text_bytes[i:i + 2], "little", signed=False)
    return 2 if (hw & 0b11) != 0b11 else 4


def build_text_map(elf_path: Path) -> Dict[int, TextInstr]:
    """Parse .text into addr -> TextInstr map."""
    with elf_path.open("rb") as f:
        elf = ELFFile(f)
        text = elf.get_section_by_name(".text")
        if not text:
            raise SystemExit("No .text section found in ELF.")
        text_addr = int(text["sh_addr"])
        text_bytes = text.data()

    mp: Dict[int, TextInstr] = {}
    i = 0
    addr = text_addr
    while i < len(text_bytes):
        sz = instr_len_riscv(text_bytes, i)
        if sz == 0 or i + sz > len(text_bytes):
            break
        chunk = text_bytes[i:i + sz]
        enc = int.from_bytes(chunk, "little", signed=False)
        mp[addr] = TextInstr(addr=addr, size=sz, enc=enc)
        i += sz
        addr += sz
    return mp


# -----------------------------
# Minimal RISC-V 32-bit decode
# -----------------------------

WRITES_RD_OPCODES_32 = {
    0x37,  # LUI
    0x17,  # AUIPC
    0x6F,  # JAL
    0x67,  # JALR
    0x03,  # LOAD
    0x13,  # OP-IMM
    0x1B,  # OP-IMM-32
    0x33,  # OP
    0x3B,  # OP-32
    0x2F,  # AMO
}


def opcode32(enc: int) -> int:
    return enc & 0x7F


def rd_from_32(enc: int) -> Optional[int]:
    op = opcode32(enc)
    rd = (enc >> 7) & 0x1F
    if op in WRITES_RD_OPCODES_32:
        return rd
    if op == 0x73:  # SYSTEM (CSR*)
        funct3 = (enc >> 12) & 0x7
        if funct3 in (0b001, 0b010, 0b011, 0b101, 0b110, 0b111):
            return rd
    return None


def srcs_from_32(enc: int) -> Tuple[int, ...]:
    op = opcode32(enc)
    funct3 = (enc >> 12) & 0x7
    rs1 = (enc >> 15) & 0x1F
    rs2 = (enc >> 20) & 0x1F

    if op in (0x37, 0x17, 0x6F):  # LUI, AUIPC, JAL
        return ()
    if op in (0x67, 0x03, 0x13, 0x1B):  # JALR, LOAD, OP-IMM, OP-IMM-32
        return (rs1,)
    if op in (0x23, 0x63, 0x33, 0x3B, 0x2F):  # STORE, BRANCH, OP, OP-32, AMO
        return (rs1, rs2)
    if op == 0x73:
        if funct3 in (0b001, 0b010, 0b011):
            return (rs1,)
        return ()
    return ()


def sign_extend(v: int, bits: int) -> int:
    sign = 1 << (bits - 1)
    return (v & (sign - 1)) - (v & sign)


def branch_target_from_32(pc: int, enc: int) -> int:
    """
    Decode B-type immediate (BRANCH) and compute target address.
    imm[12|10:5|4:1|11] << 1, sign-extended to 13 bits.
    """
    imm12 = (enc >> 31) & 0x1
    imm10_5 = (enc >> 25) & 0x3F
    imm4_1 = (enc >> 8) & 0xF
    imm11 = (enc >> 7) & 0x1
    imm = (imm12 << 12) | (imm11 << 11) | (imm10_5 << 5) | (imm4_1 << 1)
    off = sign_extend(imm, 13)
    return pc + off


# -----------------------------
# Minimal RVC (16-bit) src decode
# -----------------------------

def rvc_quadrant(enc16: int) -> int:
    return enc16 & 0x3


def rvc_funct3(enc16: int) -> int:
    return (enc16 >> 13) & 0x7


def rvc_rs1(enc16: int) -> int:
    return (enc16 >> 7) & 0x1F


def rvc_rs2(enc16: int) -> int:
    return (enc16 >> 2) & 0x1F


def rvc_rs1p(enc16: int) -> int:
    return 8 + ((enc16 >> 7) & 0x7)


def rvc_rs2p(enc16: int) -> int:
    return 8 + ((enc16 >> 2) & 0x7)


def srcs_from_16_basic(enc16: int) -> Tuple[int, ...]:
    """
    Minimal pragmatic RVC src decoding (conservative):
      - Q0: c.lw / c.sw
      - Q1: c.addi, c.beqz, c.bnez
      - Q2: c.lwsp, c.swsp, c.mv, c.add, c.jr, c.jalr
    """
    q = rvc_quadrant(enc16)
    f3 = rvc_funct3(enc16)

    # Q0
    if q == 0b00:
        if f3 == 0b010:  # c.lw uses rs1'
            return (rvc_rs1p(enc16),)
        if f3 == 0b110:  # c.sw uses rs1', rs2'
            return (rvc_rs1p(enc16), rvc_rs2p(enc16))
        return ()

    # Q1
    if q == 0b01:
        if f3 == 0b000:  # c.addi / c.nop uses rs1=rd
            r = rvc_rs1(enc16)
            return (r,) if r != 0 else ()
        if f3 == 0b110:  # c.beqz uses rs1'
            return (rvc_rs1p(enc16),)
        if f3 == 0b111:  # c.bnez uses rs1'
            return (rvc_rs1p(enc16),)
        return ()

    # Q2
    if q == 0b10:
        if f3 == 0b010:  # c.lwsp uses sp
            return (2,)
        if f3 == 0b110:  # c.swsp uses sp and rs2
            return (2, rvc_rs2(enc16))
        if f3 == 0b100:
            rs2 = rvc_rs2(enc16)
            rs1 = rvc_rs1(enc16)
            bit12 = (enc16 >> 12) & 0x1

            # rs2==0 => c.jr/c.jalr uses rs1
            if rs2 == 0:
                return (rs1,) if rs1 != 0 else ()

            # rs2!=0:
            # bit12==0 => c.mv uses rs2
            # bit12==1 => c.add uses rs1 and rs2
            if bit12 == 0:
                return (rs2,) if rs2 != 0 else ()
            srcs = []
            if rs1 != 0:
                srcs.append(rs1)
            if rs2 != 0:
                srcs.append(rs2)
            return tuple(srcs)

        return ()

    return ()


# -----------------------------
# ExecEvent build
# -----------------------------

def build_exec_events(trace: List[Tuple[int, int]], text_map: Dict[int, TextInstr]) -> List[ExecEvent]:
    evs: List[ExecEvent] = []
    for tick, pc in trace:
        ins = text_map.get(pc)
        if not ins:
            continue

        if ins.size == 4:
            op32 = opcode32(ins.enc)
            rd = rd_from_32(ins.enc)
            srcs = srcs_from_32(ins.enc)
            is_branch = (op32 == 0x63)
            br_rs1 = ((ins.enc >> 15) & 0x1F) if is_branch else None
            br_rs2 = ((ins.enc >> 20) & 0x1F) if is_branch else None
            br_target = branch_target_from_32(pc, ins.enc) if is_branch else None
            br_fallthrough = pc + 4 if is_branch else None
        else:
            op32 = None
            rd = None  # keep minimal: only 32-bit writes used for write-before-use
            enc16 = ins.enc & 0xFFFF
            srcs = srcs_from_16_basic(enc16)
            is_branch = False
            br_rs1 = br_rs2 = br_target = br_fallthrough = None

        evs.append(
            ExecEvent(
                tick=tick,
                pc=pc,
                ins=ins,
                opcode32=op32,
                rd=rd,
                srcs=srcs,
                is_branch=is_branch,
                br_rs1=br_rs1,
                br_rs2=br_rs2,
                br_target=br_target,
                br_fallthrough=br_fallthrough,
            )
        )
    return evs


# -----------------------------
# Helpers
# -----------------------------

def add_candidate(
    best: Dict[Tuple[int, str], Candidate],
    tick: int,
    pc: int,
    reg: str,
    add_score: float,
    reason: str
) -> None:
    """
    Merge by (tick, reg). Note: pc is stored in the Candidate and should be consistent
    because (tick,reg) comes from a specific executed instruction event.
    """
    key = (tick, reg)
    if key not in best:
        best[key] = Candidate(tick=tick, pc=pc, reg=reg, score=add_score, reasons=[reason])
        return
    c = best[key]
    c.score += add_score
    if reason not in c.reasons:
        c.reasons.append(reason)


def first_divergence_index(pcs_a: List[int], pcs_b: List[int]) -> int:
    n = min(len(pcs_a), len(pcs_b))
    i = 0
    while i < n and pcs_a[i] == pcs_b[i]:
        i += 1
    return i


def last_control_flow_idx(evs: List[ExecEvent], prefix_len: int) -> Optional[int]:
    for i in range(prefix_len - 1, -1, -1):
        op = evs[i].opcode32
        if op in (0x63, 0x67, 0x6F):  # BRANCH, JALR, JAL
            return i
    return None


def branch_entropy_map(
    trace: List[Tuple[int, int]],
    text_map: Dict[int, TextInstr],
    min_samples: int,
) -> Dict[int, Dict[str, float]]:
    """Compute per-branch dynamic taken-rate and entropy using the *raw* trace.

    Only conditional 32-bit BRANCH (opcode 0x63) are supported.

    Returns mapping: pc -> {"taken": int, "not_taken": int, "p_taken": float, "entropy": float}
    where entropy is Shannon entropy in bits (0..1 for a Bernoulli).
    """
    counts: Dict[int, List[int]] = {}  # pc -> [taken, not_taken]
    for i in range(len(trace) - 1):
        pc = trace[i][1]
        next_pc = trace[i + 1][1]

        ins = text_map.get(pc)
        if not ins or ins.size != 4:
            continue
        if opcode32(ins.enc) != 0x63:
            continue

        target = branch_target_from_32(pc, ins.enc)
        fallthrough = pc + 4
        if next_pc == target:
            counts.setdefault(pc, [0, 0])[0] += 1
        elif next_pc == fallthrough:
            counts.setdefault(pc, [0, 0])[1] += 1
        else:
            # unknown successor (exceptions/interrupts/jalr etc.)
            continue

    out: Dict[int, Dict[str, float]] = {}
    for pc, (taken, not_taken) in counts.items():
        tot = taken + not_taken
        if tot < min_samples:
            continue
        p = taken / tot
        # Shannon entropy for Bernoulli variable (in bits).
        if p <= 0.0 or p >= 1.0:
            h = 0.0
        else:
            h = -(p * math.log2(p) + (1 - p) * math.log2(1 - p))
        out[pc] = {
            "taken": float(taken),
            "not_taken": float(not_taken),
            "p_taken": float(p),
            "entropy": float(h),
        }
    return out


def basic_block_hotness(evs: List[ExecEvent]) -> Tuple[List[int], Dict[int, int]]:
    """Compute a simple dynamic basic-block segmentation and block start frequency.

    A new block starts when:
      - the previous instruction was control-flow (branch/jal/jalr), OR
      - PC is not sequential (pc != prev_pc + prev_size)

    Returns:
      - bb_start_pc_idx: list mapping event index -> block start PC
      - bb_start_freq: mapping block start PC -> number of times the block started
    """
    if not evs:
        return ([], {})

    bb_start_pc_idx: List[int] = [0] * len(evs)
    bb_start_freq: Dict[int, int] = {}

    start_pc = evs[0].pc
    bb_start_freq[start_pc] = bb_start_freq.get(start_pc, 0) + 1
    bb_start_pc_idx[0] = start_pc

    for i in range(1, len(evs)):
        prev = evs[i - 1]
        cur = evs[i]
        prev_is_cf = prev.opcode32 in (0x63, 0x67, 0x6F)
        is_sequential = (cur.pc == (prev.pc + prev.ins.size))

        if prev_is_cf or (not is_sequential):
            start_pc = cur.pc
            bb_start_freq[start_pc] = bb_start_freq.get(start_pc, 0) + 1

        bb_start_pc_idx[i] = start_pc

    return bb_start_pc_idx, bb_start_freq


def build_dynamic_cfg_from_trace(
    trace: List[Tuple[int, int]],
    text_map: Dict[int, TextInstr],
) -> Tuple[Dict[int, List[int]], Dict[int, List[int]], List[int], List[int]]:
    """Build a dynamic CFG from the observed consecutive PC transitions in the raw trace.

    Returns (succ, pred, roots, exits) where:
      - succ[pc] is a list of unique successors
      - pred[pc] is a list of unique predecessors
      - roots: candidate entry PCs (first resolved PC + nodes with no preds + any unreachable components)
      - exits: candidate exit PCs (last resolved PC + nodes with no succs)

    This CFG is *dynamic* (only edges observed in the trace). It is intentionally conservative
    and does not attempt to recover missing static edges (e.g., indirect jumps).
    """
    # Collect edges only between PCs that resolve to .text.
    succ_set: Dict[int, set] = {}
    pred_set: Dict[int, set] = {}
    resolved_pcs: List[int] = [pc for _, pc in trace if pc in text_map]
    if not resolved_pcs:
        return ({}, {}, [], [])

    for i in range(len(trace) - 1):
        a = trace[i][1]
        b = trace[i + 1][1]
        if a not in text_map or b not in text_map:
            continue
        if a == b:
            continue
        succ_set.setdefault(a, set()).add(b)
        pred_set.setdefault(b, set()).add(a)

    nodes = set(resolved_pcs)
    for pc in nodes:
        succ_set.setdefault(pc, set())
        pred_set.setdefault(pc, set())

    first_pc = resolved_pcs[0]
    last_pc = resolved_pcs[-1]

    roots = {first_pc}
    # Add nodes with no predecessors as roots.
    for pc in nodes:
        if len(pred_set.get(pc, set())) == 0:
            roots.add(pc)

    # Compute reachability from current roots; treat any disconnected components as additional roots.
    stack = list(roots)
    seen = set(stack)
    while stack:
        cur = stack.pop()
        for nxt in succ_set.get(cur, set()):
            if nxt in seen:
                continue
            seen.add(nxt)
            stack.append(nxt)
    unreachable = nodes - seen
    roots |= unreachable

    exits = {last_pc}
    for pc in nodes:
        if len(succ_set.get(pc, set())) == 0:
            exits.add(pc)

    succ = {pc: sorted(list(v)) for pc, v in succ_set.items()}
    pred = {pc: sorted(list(v)) for pc, v in pred_set.items()}
    return succ, pred, sorted(list(roots)), sorted(list(exits))


def dominator_subtree_sizes(
    nodes: List[int],
    pred: Dict[int, List[int]],
    roots: List[int],
) -> Dict[int, int]:
    """Compute dominator tree subtree sizes for each node (dynamic graph).

    Uses an iterative bitset dominance computation plus idom extraction.
    Subtree size is a proxy for "how much of the observed execution is control-dependent" on a node.
    """
    if not nodes:
        return {}

    idx = {pc: i for i, pc in enumerate(nodes)}
    n = len(nodes)
    virt = n
    all_mask = (1 << (n + 1)) - 1

    roots_idx = [idx[pc] for pc in roots if pc in idx]
    if not roots_idx:
        roots_idx = [0]

    pred_idx: List[List[int]] = [[] for _ in range(n + 1)]
    for pc, ps in pred.items():
        if pc not in idx:
            continue
        i = idx[pc]
        pred_idx[i] = [idx[p] for p in ps if p in idx]
    for r in roots_idx:
        pred_idx[r].append(virt)
    pred_idx[virt] = []

    dom: List[int] = [all_mask] * (n + 1)
    dom[virt] = 1 << virt

    changed = True
    # Iterate to a fixed point.
    while changed:
        changed = False
        for i in range(n):
            inter = all_mask
            for p in pred_idx[i]:
                inter &= dom[p]
            new = inter | (1 << i)
            if new != dom[i]:
                dom[i] = new
                changed = True

    # Extract immediate dominators (idom) from dom bitsets.
    idom: List[int] = [virt] * (n + 1)
    root_set = set(roots_idx)
    for i in range(n):
        if i in root_set:
            idom[i] = virt
            continue

        strict = dom[i] & ~(1 << i)
        if strict == 0:
            idom[i] = virt
            continue

        cand = None
        tmp = strict
        while tmp:
            lsb = tmp & -tmp
            d = lsb.bit_length() - 1
            tmp ^= lsb
            # Pick the strict dominator dominated by all other strict dominators.
            if (strict & ~dom[d]) == 0:
                cand = d
                break
        idom[i] = cand if cand is not None else virt

    # Build dominator tree and compute subtree sizes.
    children: List[List[int]] = [[] for _ in range(n + 1)]
    for i in range(n):
        children[idom[i]].append(i)

    sizes: List[int] = [0] * (n + 1)

    def dfs(u: int) -> int:
        total = 0
        for v in children[u]:
            total += dfs(v)
        if u != virt:
            total += 1
        sizes[u] = total
        return total

    dfs(virt)

    return {nodes[i]: int(sizes[i]) for i in range(n)}


def dedup_by_pc_reg(
    candidates: List[Candidate],
    keep_other_ticks: int = 2,
) -> List[Dict]:
    """
    Group candidates by (pc, reg). For each group:
      - pick the entry with highest score (tie-break: earlier tick)
      - store up to `keep_other_ticks` additional ticks in "other_ticks"
    Returns list of dicts containing: pc, reg, best_tick, best_score, reasons, other_ticks
    """
    groups: Dict[Tuple[int, str], List[Candidate]] = {}
    for c in candidates:
        groups.setdefault((c.pc, c.reg), []).append(c)

    out: List[Dict] = []
    for (pc, reg), lst in groups.items():
        lst.sort(key=lambda x: (-x.score, x.tick))
        best = lst[0]
        other_ticks: List[int] = []
        seen = {best.tick}
        for c in lst[1:]:
            if c.tick in seen:
                continue
            other_ticks.append(c.tick)
            seen.add(c.tick)
            if len(other_ticks) >= keep_other_ticks:
                break

        out.append({
            "pc": pc,
            "reg": reg,
            "tick_start": best.tick,
            "score": best.score,
            "reasons": best.reasons,
            "other_ticks": other_ticks,
        })

    out.sort(key=lambda x: (-x["score"], x["tick_start"], x["reg"]))
    return out


# -----------------------------
# Ranking logic
# -----------------------------

def rank_candidates_tick_level(
    evs: List[ExecEvent],
    lookahead: int,
    divergence_window_idx: Optional[Tuple[int, int]],
    last_cf_index: Optional[int],
    include_x0: bool,
    use_branch_last_def: bool,
    branch_def_lookback: int,
    branch_def_weight: float,
    branch_entropy: Dict[int, Dict[str, float]],
    branch_entropy_weight: float,
    bb_start_pc_idx: List[int],
    bb_start_freq: Dict[int, int],
    bb_weight: float,
    dom_sizes: Dict[int, int],
    postdom_sizes: Dict[int, int],
    dom_weight: float,
    postdom_weight: float,
    nop_weight: float,
    nop_model: str,
    nop_max_bits: int,
    flip_instruction: bool,
    flip_model: str,
    flip_max_bits: int,
    debug: bool,
) -> List[Candidate]:
    """
    Produce tick-level candidates (tick,pc,reg) with scores and reasons.
    """
    best: Dict[Tuple[int, str], Candidate] = {}
    visited_pcs = {e.pc for e in evs}

    div_start, div_end = divergence_window_idx if divergence_window_idx else (None, None)

    def in_div_window(i: int) -> bool:
        if div_start is None or div_end is None:
            return False
        return div_start <= i < div_end

    # DEBUG counters
    cnt_16 = cnt_32 = 0
    cnt_32_branch = 0
    cnt_32_rd = 0
    cnt_16_src_nonempty = 0
    cnt_32_src_nonempty = 0

    for e in evs:
        if e.ins.size == 2:
            cnt_16 += 1
            if e.srcs:
                cnt_16_src_nonempty += 1
        else:
            cnt_32 += 1
            if e.is_branch:
                cnt_32_branch += 1
            if e.rd is not None:
                cnt_32_rd += 1
            if e.srcs:
                cnt_32_src_nonempty += 1

    # 1) Branch operands + border + divergence bonus
    cnt_branch_operand_emits = 0
    cnt_border_branches = 0

    # Track last definition (write) of each integer register to support "branch operand -> last def".
    last_def: Dict[int, Tuple[int, int, int]] = {}  # reg -> (event_index, tick, pc)

    for i, e in enumerate(evs):
        # Update last-def table
        if e.rd is not None:
            last_def[int(e.rd)] = (i, int(e.tick), int(e.pc))

        if not e.is_branch:
            continue

        regs: List[int] = []
        if e.br_rs1 is not None:
            regs.append(e.br_rs1)
        if e.br_rs2 is not None:
            regs.append(e.br_rs2)

        # Optional: prefer injecting the *definition* of the operand rather than the branch itself.
        if use_branch_last_def:
            for r in regs:
                if r == 0 and not include_x0:
                    continue
                if r not in last_def:
                    continue
                def_i, def_tick, def_pc = last_def[r]
                if i - def_i > branch_def_lookback:
                    continue
                add_candidate(best, def_tick, def_pc, f"x{r}", branch_def_weight, "branch-operand-last-def")
                cnt_branch_operand_emits += 1

                if branch_entropy_weight > 0.0 and e.pc in branch_entropy:
                    h = float(branch_entropy[e.pc]["entropy"])
                    add_candidate(best, def_tick, def_pc, f"x{r}", branch_entropy_weight * h, f"branch-entropy(H={h:.3f})")

                if bb_weight > 0.0 and 0 <= def_i < len(bb_start_pc_idx):
                    start_pc = bb_start_pc_idx[def_i]
                    freq = int(bb_start_freq.get(start_pc, 1))
                    add_candidate(best, def_tick, def_pc, f"x{r}", bb_weight * math.log1p(freq), f"bb-hot(freq={freq})")

        for r in regs:
            if r == 0 and not include_x0:
                continue
            add_candidate(best, e.tick, e.pc, f"x{r}", 2.0, "branch-operand")
            cnt_branch_operand_emits += 1

            if branch_entropy_weight > 0.0 and e.pc in branch_entropy:
                h = float(branch_entropy[e.pc]["entropy"])
                add_candidate(best, e.tick, e.pc, f"x{r}", branch_entropy_weight * h, f"branch-entropy(H={h:.3f})")

            if bb_weight > 0.0:
                start_pc = bb_start_pc_idx[i] if 0 <= i < len(bb_start_pc_idx) else e.pc
                freq = int(bb_start_freq.get(start_pc, 1))
                add_candidate(best, e.tick, e.pc, f"x{r}", bb_weight * math.log1p(freq), f"bb-hot(freq={freq})")

        unvisited = False
        if e.br_target is not None and e.br_target not in visited_pcs:
            unvisited = True
        if e.br_fallthrough is not None and e.br_fallthrough not in visited_pcs:
            unvisited = True

        if unvisited:
            cnt_border_branches += 1
            for r in regs:
                if r == 0 and not include_x0:
                    continue
                add_candidate(best, e.tick, e.pc, f"x{r}", 3.0, "border-branch(unvisited-successor)")

        if in_div_window(i):
            for r in regs:
                if r == 0 and not include_x0:
                    continue
                add_candidate(best, e.tick, e.pc, f"x{r}", 4.0, "near-divergence")

    # 2) Boost for operands of last control-flow in common prefix (optional)
    if last_cf_index is not None and 0 <= last_cf_index < len(evs):
        e = evs[last_cf_index]
        if e.is_branch:
            for r in (e.br_rs1, e.br_rs2):
                if r is None:
                    continue
                if r == 0 and not include_x0:
                    continue
                add_candidate(best, e.tick, e.pc, f"x{r}", 5.0, "last-control-flow-in-prefix")

    # 3) Write-before-use (32-bit writes only here)
    n = len(evs)
    cnt_wbu_considered = 0
    cnt_wbu_matched = 0

    for i, e in enumerate(evs):
        if e.rd is None:
            continue
        if e.rd == 0 and not include_x0:
            continue

        cnt_wbu_considered += 1

        upper = min(n, i + 1 + lookahead)
        used_soon = False
        for j in range(i + 1, upper):
            if e.rd in evs[j].srcs:
                used_soon = True
                break
        if not used_soon:
            continue

        cnt_wbu_matched += 1
        add_candidate(best, e.tick, e.pc, f"x{e.rd}", 1.0, f"write-before-use(lookahead={lookahead})")

        if bb_weight > 0.0:
            start_pc = bb_start_pc_idx[i] if 0 <= i < len(bb_start_pc_idx) else e.pc
            freq = int(bb_start_freq.get(start_pc, 1))
            add_candidate(best, e.tick, e.pc, f"x{e.rd}", bb_weight * math.log1p(freq), f"bb-hot(freq={freq})")

        if in_div_window(i):
            add_candidate(best, e.tick, e.pc, f"x{e.rd}", 2.0, "near-divergence")

    out = list(best.values())

    # 3.5) Optional bonus: (post)dominator influence on the *dynamic* CFG.
    if dom_weight > 0.0:
        for c in out:
            s = dom_sizes.get(c.pc)
            if not s:
                continue
            c.score += dom_weight * math.log1p(float(s))
            c.reasons.append(f"dominator(size={int(s)})")

    if postdom_weight > 0.0:
        for c in out:
            s = postdom_sizes.get(c.pc)
            if not s:
                continue
            c.score += postdom_weight * math.log1p(float(s))
            c.reasons.append(f"postdominator(size={int(s)})")

    # 4) Optional bonus: prefer candidates whose *instruction* is skippable (turnable into NOP)
    # via a consecutive-bit flip model. This is an extra heuristic; disabled by default.
    if nop_weight > 0.0:
        # Build index pc->(enc,size) once
        pc_to_ins: Dict[int, Tuple[int, int]] = {e.pc: (e.ins.enc, e.ins.size) for e in evs}
        for c in out:
            tup = pc_to_ins.get(c.pc)
            if not tup:
                continue
            enc, sz = tup
            info = nop_flip_info(enc, sz, model=nop_model, k=nop_max_bits)
            if not info or not info.get("possible"):
                continue

            # Metric used for the bonus depends on the model.
            if nop_model == "exact":
                m = info.get("exact_run", {}).get("run_len")
            elif nop_model == "window":
                m = info.get("window", {}).get("window_len")
            else:
                m = info.get("popcount")

            metric = int(m) if m is not None else 0
            bonus = nop_weight if metric == 0 else (nop_weight / max(1, metric))
            c.score += bonus
            c.reasons.append(f"nop-skippable(model={nop_model},k={nop_max_bits},metric={metric})")

    # 5) Optional bonus: prefer candidates whose *instruction* can be flipped into a security-relevant
    # semantic variant (e.g., branch inversion) under a bitflip model/budget.
    if flip_instruction:
        pc_to_ins: Dict[int, Tuple[int, int]] = {e.pc: (e.ins.enc, e.ins.size) for e in evs}
        pc_to_flip: Dict[int, List[Dict]] = {}

        def metric_for(info: Dict) -> Optional[int]:
            if flip_model == "exact":
                m = info.get("exact_run", {}).get("run_len")
            elif flip_model == "window":
                m = info.get("window", {}).get("window_len")
            else:
                m = info.get("popcount")
            return int(m) if m is not None else None

        for c in out:
            tup = pc_to_ins.get(c.pc)
            if not tup:
                continue
            enc, sz = tup
            if c.pc not in pc_to_flip:
                pc_to_flip[c.pc] = flip_feasibility(enc, sz, model=flip_model, k=flip_max_bits)
            infos = pc_to_flip[c.pc]

            best_bonus = 0.0
            best_kind = None
            best_metric = None
            for info in infos:
                if not info.get("possible"):
                    continue
                w = float(info.get("weight", 0.0))
                m = metric_for(info)
                if m is None:
                    continue
                bonus = w / max(1, m)
                if bonus > best_bonus:
                    best_bonus = bonus
                    best_kind = str(info.get("kind"))
                    best_metric = m

            if best_bonus > 0.0:
                c.score += best_bonus
                c.reasons.append(f"flip(kind={best_kind},model={flip_model},k={flip_max_bits},metric={best_metric})")
    out.sort(key=lambda c: (-c.score, c.tick, c.reg))

    if debug:
        print("=== QUICK DEBUG STATS ===")
        print(f"Decoded exec events: {len(evs)}")
        print(f"16-bit events: {cnt_16} ; with non-empty srcs (RVC basic): {cnt_16_src_nonempty}")
        print(f"32-bit events: {cnt_32} ; with non-empty srcs: {cnt_32_src_nonempty}")
        print(f"32-bit branch events: {cnt_32_branch}")
        print(f"32-bit write events (rd!=None): {cnt_32_rd}")
        print()
        print(f"Branch-operand emits (pre-dedup): {cnt_branch_operand_emits}")
        print(f"Border branches found: {cnt_border_branches} (branch count={cnt_32_branch})")
        print()
        print(f"Write-before-use considered writes: {cnt_wbu_considered}")
        print(f"Write-before-use matched (use within lookahead): {cnt_wbu_matched}")
        print(f"Unique candidates after merge/dedup (tick,reg): {len(out)}")
        print("=========================")

    return out


# -----------------------------
# CLI + Output
# -----------------------------

def main() -> None:
    ap = argparse.ArgumentParser(description="Ranked preprocessing for register injection points (RISC-V).")
    ap.add_argument("--elf", required=True, type=Path, help="Path to RISC-V ELF")
    ap.add_argument("--trace", required=True, type=Path, help="Trace file (tick + PC per executed instruction)")
    ap.add_argument("--trace2", type=Path, default=None, help="Optional second trace for divergence bonus")
    ap.add_argument("--translate", type=Path, default=None,
                    help="Optional translation log path override. If omitted, translation is auto-detected from --trace when translate(...) lines are present.")

    ap.add_argument("--out", type=Path, default=Path("ranked_injection_points.json"), help="Output JSON file")
    ap.add_argument("--gen-faults", action="store_true",
                    help="Generate a grouped fault file from ranked candidates.")
    ap.add_argument("--faults-out", type=Path, default=None,
                    help="Output path for generated fault file (default: <out>.faults)")
    ap.add_argument("--tick-advance", type=int, default=100000,
                    help="Ticks to subtract from each candidate tick_start in generated faults (default: 100000)")
    ap.add_argument("--topk", type=int, default=500, help="Keep only top-k candidates in output")
    ap.add_argument("--lookahead", type=int, default=64, help="Lookahead window for write-before-use")
    ap.add_argument("--div-window", type=int, default=512, help="How many executed instructions before divergence get 'near-divergence' bonus")
    ap.add_argument("--include-x0", action="store_true", help="Include x0 as a possible injection register (default: excluded)")
    ap.add_argument("--debug", action="store_true", help="Print quick debug stats")

    # V3 scoring knobs (generic, trace-only)
    ap.add_argument("--bb-weight", type=float, default=0.25,
                    help="Bonus weight based on dynamic basic-block hotness (log1p(block_start_frequency)). 0 disables.")
    ap.add_argument("--branch-entropy-weight", type=float, default=1.0,
                    help="Bonus weight for branch operands based on dynamic branch entropy (0..1). 0 disables.")
    ap.add_argument("--branch-entropy-min-samples", type=int, default=16,
                    help="Minimum (taken+not_taken) samples required to compute branch entropy for a PC.")
    ap.add_argument("--no-branch-last-def", action="store_true", default=False,
                    help="Disable branch-operand last-definition targeting (V3 enables it by default).")
    ap.add_argument("--branch-def-lookback", type=int, default=256,
                    help="How far back (in executed instructions) to search for last definition of a branch operand.")
    ap.add_argument("--branch-def-weight", type=float, default=2.5,
                    help="Score added for candidates emitted at the last definition of a branch operand.")

    # Dominator / post-dominator (dynamic CFG) scoring knobs
    ap.add_argument("--dom-weight", type=float, default=0.0,
                    help="Bonus weight based on dynamic dominator subtree size (log1p(size)). 0 disables.")
    ap.add_argument("--postdom-weight", type=float, default=0.0,
                    help="Bonus weight based on dynamic post-dominator subtree size (log1p(size)). 0 disables.")
    ap.add_argument("--dom-max-nodes", type=int, default=20000,
                    help="Safety limit: if dynamic CFG has > this many nodes, dominator analysis is skipped.")

    # Optional extra scoring/info: instruction skippability (turn into NOP via consecutive-bit flips)
    ap.add_argument("--nop-model", choices=["exact", "window", "popcount"], default="exact",
                    help="Model for NOP feasibility: exact (flip exactly k consecutive bits), window (diff bits within window), popcount (diff bitcount <=k).")
    ap.add_argument("--nop-weight", type=float, default=0.0,
                    help="If >0, add bonus score for candidates whose instruction can become a NOP. Bonus = nop_weight/min_bits (or nop_weight if already NOP).")
    ap.add_argument("--nop-max-bits", type=int, default=0,
                    help="Max bits budget (k) for the chosen nop-model. k<=0 disables NOP scoring/conversion unless already NOP.")
    ap.add_argument("--nop-info", action="store_true",
                    help="Include NOP-skippability metadata for each output entry.")
    ap.add_argument("--multi-inj", action="store_true",
                    help="When used with --nop-info, decompose the NOP diff mask into the minimal number of consecutive-bit faults and craft memory-fault injections (M-lines).")
    ap.add_argument("--nop-stats", action="store_true",
                    help="Print overlap stats: how many .text / executed PCs / ranked candidates are NOP-possible under (nop-model, nop-max-bits).")

    # Optional extra scoring/info: instruction semantic flips (same operands, different meaning)
    ap.add_argument("--flip-instruction", action="store_true",
                    help="Enable instruction semantic flip analysis (e.g., beq<->bne, add<->sub) and add security-relevant score bonuses.")
    ap.add_argument("--flip-model", choices=["exact", "window", "popcount"], default="popcount",
                    help="Model for flip feasibility: exact (flip exactly k consecutive bits), window (diff bits within window), popcount (diff bitcount <=k).")
    ap.add_argument("--flip-max-bits", type=int, default=1,
                    help="Max bits budget (k) for the chosen flip-model. Default 1 (single-bit flips).")

    # Dedup is DEFAULT ON
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--dedup-pc-reg", action="store_true", default=True,
                   help="Deduplicate by (pc,reg) and keep best tick + 2 other ticks (default: ON)")
    g.add_argument("--no-dedup-pc-reg", action="store_true", default=False,
                   help="Disable (pc,reg) deduplication (keep tick-level candidates)")

    ap.add_argument("--other-ticks", type=int, default=2, help="How many extra ticks to store per (pc,reg) group (default: 2)")

    # Fault parameters (explicit, minimal)
    ap.add_argument("--mode", type=int, default=1)
    ap.add_argument("--first-delay", type=int, default=0)
    ap.add_argument("--delay", type=int, default=0)
    ap.add_argument("--bit-index", type=int, default=0)
    ap.add_argument("--num-bits", type=int, default=1)

    args = ap.parse_args()

    # Convenience: multi-inj implies we want nop metadata in the output.
    if args.multi_inj:
        args.nop_info = True

    if args.lookahead <= 0:
        raise SystemExit("--lookahead must be >= 1")
    if args.div_window <= 0:
        raise SystemExit("--div-window must be >= 1")
    if args.topk <= 0:
        raise SystemExit("--topk must be >= 1")
    if args.tick_advance < 0:
        raise SystemExit("--tick-advance must be >= 0")
    if args.num_bits <= 0:
        raise SystemExit("--num-bits must be >= 1")
    if args.bit_index < 0:
        raise SystemExit("--bit-index must be >= 0")
    if args.other_ticks < 0:
        raise SystemExit("--other-ticks must be >= 0")
    if args.nop_weight < 0.0:
        raise SystemExit("--nop-weight must be >= 0")
    if args.nop_max_bits < 0:
        raise SystemExit("--nop-max-bits must be >= 0")
    if args.bb_weight < 0.0:
        raise SystemExit("--bb-weight must be >= 0")
    if args.branch_entropy_weight < 0.0:
        raise SystemExit("--branch-entropy-weight must be >= 0")
    if args.branch_entropy_min_samples <= 0:
        raise SystemExit("--branch-entropy-min-samples must be >= 1")
    if args.branch_def_lookback < 0:
        raise SystemExit("--branch-def-lookback must be >= 0")
    if args.dom_weight < 0.0:
        raise SystemExit("--dom-weight must be >= 0")
    if args.postdom_weight < 0.0:
        raise SystemExit("--postdom-weight must be >= 0")
    if args.dom_max_nodes <= 0:
        raise SystemExit("--dom-max-nodes must be >= 1")
    if args.flip_max_bits < 0:
        raise SystemExit("--flip-max-bits must be >= 0")

    # Compute dedup boolean
    dedup_pc_reg = (not args.no_dedup_pc_reg)

    text_map = build_text_map(args.elf)

    trace1 = parse_exec_trace(args.trace)
    evs1 = build_exec_events(trace1, text_map)

    # Translation handling:
    # - If --translate is given, use it.
    # - Otherwise, auto-parse translations from --trace (mixed trace+MMU logs).
    tr_source = args.translate if args.translate is not None else args.trace
    tr_index = parse_translation_log(tr_source)
    has_translation = len(tr_index) > 0
    if args.debug:
        if has_translation:
            print(f"[debug] translation entries loaded: {len(tr_index)} distinct virtual addresses from {tr_source}")
        else:
            print(f"[debug] no translation entries detected in {tr_source}; physical_address will not be emitted")

    # Dynamic metrics derived from trace only (generic): branch entropy and basic-block hotness.
    br_entropy = branch_entropy_map(trace1, text_map, min_samples=args.branch_entropy_min_samples)
    bb_idx, bb_freq = basic_block_hotness(evs1)

    # Dynamic CFG dominators/post-dominators (optional, can be costly).
    dom_sizes: Dict[int, int] = {}
    postdom_sizes: Dict[int, int] = {}
    if (args.dom_weight > 0.0) or (args.postdom_weight > 0.0):
        succ, pred, roots, exits = build_dynamic_cfg_from_trace(trace1, text_map)
        node_list = sorted(succ.keys())
        if len(node_list) > args.dom_max_nodes:
            print(f"[!] dominator analysis skipped: dynamic CFG nodes={len(node_list)} > --dom-max-nodes={args.dom_max_nodes}")
        else:
            dom_sizes = dominator_subtree_sizes(node_list, pred, roots)
            # Post-dominators: dominators on the reversed graph rooted at exits.
            rev_pred = succ  # in reversed graph, predecessors are original successors
            postdom_sizes = dominator_subtree_sizes(node_list, rev_pred, exits)

    # Optional: print NOP feasibility statistics before ranking (helps diagnose 'no overlap').
    if args.nop_stats:
        executed_pcs = {pc for _, pc in trace1}
        executed_pcs_in_text = {e.pc for e in evs1}

        def is_nop_possible_for_pc(pc: int) -> bool:
            ins = text_map.get(pc)
            if not ins:
                return False
            info = nop_flip_info(ins.enc, ins.size, model=args.nop_model, k=args.nop_max_bits)
            return bool(info and info.get("possible"))

        text_nop = sum(1 for pc in text_map.keys() if is_nop_possible_for_pc(pc))
        exec_nop = sum(1 for pc in executed_pcs_in_text if is_nop_possible_for_pc(pc))
        # Useful to know how much of the trace couldn't be resolved to .text.
        unresolved = len(executed_pcs) - len(executed_pcs_in_text)

        print("=== NOP STATS ===")
        print(f"nop-model={args.nop_model} k={args.nop_max_bits}")
        print(f".text instructions: {len(text_map)} ; NOP-possible: {text_nop}")
        print(f"executed PCs in trace: {len(executed_pcs)} ; resolved in .text: {len(executed_pcs_in_text)} ; unresolved: {unresolved}")
        print(f"executed PCs (in .text) that are NOP-possible: {exec_nop}")
        print("=================")

    divergence_window = None
    last_cf = None

    if args.trace2 is not None:
        trace2 = parse_exec_trace(args.trace2)
        evs2 = build_exec_events(trace2, text_map)

        pcs1 = [e.pc for e in evs1]
        pcs2 = [e.pc for e in evs2]
        div = first_divergence_index(pcs1, pcs2)

        start = max(0, div - args.div_window)
        end = min(len(evs1), div)
        divergence_window = (start, end)

        last_cf = last_control_flow_idx(evs1, div)

    tick_level = rank_candidates_tick_level(
        evs=evs1,
        lookahead=args.lookahead,
        divergence_window_idx=divergence_window,
        last_cf_index=last_cf,
        include_x0=args.include_x0,
        use_branch_last_def=(not args.no_branch_last_def),
        branch_def_lookback=args.branch_def_lookback,
        branch_def_weight=args.branch_def_weight,
        branch_entropy=br_entropy,
        branch_entropy_weight=args.branch_entropy_weight,
        bb_start_pc_idx=bb_idx,
        bb_start_freq=bb_freq,
        bb_weight=args.bb_weight,
        dom_sizes=dom_sizes,
        postdom_sizes=postdom_sizes,
        dom_weight=args.dom_weight,
        postdom_weight=args.postdom_weight,
        nop_weight=args.nop_weight,
        nop_model=args.nop_model,
        nop_max_bits=args.nop_max_bits,
        flip_instruction=args.flip_instruction,
        flip_model=args.flip_model,
        flip_max_bits=args.flip_max_bits,
        debug=args.debug,
    )

    if args.nop_stats:
        # How many of the produced candidates (tick-level unique (tick,reg)) are NOP-possible at their PC.
        uniq_candidate_pcs = {c.pc for c in tick_level}
        cand_nop = 0
        for pc in uniq_candidate_pcs:
            ins = text_map.get(pc)
            if not ins:
                continue
            info = nop_flip_info(ins.enc, ins.size, model=args.nop_model, k=args.nop_max_bits)
            if info and info.get("possible"):
                cand_nop += 1
        print(f"[nop-stats] unique candidate PCs: {len(uniq_candidate_pcs)} ; NOP-possible among them: {cand_nop}")

    if dedup_pc_reg:
        grouped = dedup_by_pc_reg(tick_level, keep_other_ticks=args.other_ticks)

        # Now emit topk groups
        grouped = grouped[: args.topk]

        out_list = []
        for cand_idx, g in enumerate(grouped, start=1):
            reg = g["reg"]
            tick_start = g["tick_start"]
            fault_string = f"{args.mode},{args.first_delay},{tick_start},{args.delay},{reg},{args.bit_index},{args.num_bits}"

            nop_meta = None
            if args.nop_info:
                ins = text_map.get(g["pc"])
                if ins:
                    raw = nop_flip_info(ins.enc, ins.size, model=args.nop_model, k=args.nop_max_bits)
                    if raw:
                        multi = None
                        if args.multi_inj:
                            # Minimal set of consecutive-bit faults to realize the diff mask exactly.
                            width = int(raw.get("width_bits", ins.size * 8))
                            mask_int = int(raw["diff_mask"], 16)
                            runs = ones_runs(mask_int, width)
                            faults = []
                            for start_bit, run_len in runs:
                                byte_addr, bit_in_byte = compute_byte_bit(g["pc"], start_bit)
                                end_bit = start_bit + run_len - 1
                                faults.append({
                                    "insn_bit_range": f"[{int(start_bit)}, {int(end_bit)}]",
                                    "byte_offset": int(byte_addr - g["pc"]),
                                    "bit_index": int(bit_in_byte),
                                    "num_bits": int(run_len),
                                })
                            multi = {
                                "mem_size": int(ins.size),
                                "min_faults": int(len(runs)),
                                "faults": faults,
                            }
                        nop_meta = format_nop_meta(raw, pc=g["pc"], tick_start=tick_start, multi_inj=multi)

            flip_meta = None
            if args.flip_instruction:
                ins = text_map.get(g["pc"])
                if ins:
                    infos = flip_feasibility(ins.enc, ins.size, model=args.flip_model, k=args.flip_max_bits)
                    possible = [i for i in infos if i.get("possible")]
                    if possible:
                        # Store a compact list of feasible transformations in JSON.
                        flip_meta = [
                            {
                                "flip_kind": i.get("kind"),
                                "description": i.get("desc"),
                                "original": i.get("original"),
                                "mask": i.get("mask"),
                                "target": i.get("new"),
                            }
                            for i in possible
                        ]

            pa = resolve_pa_for_pc_tick(g["pc"], tick_start, tr_index) if has_translation else None

            out_obj = {
                "candidate": cand_idx,
                "fault": {
                    "mode": args.mode,
                    "first_delay": args.first_delay,
                    "tick_start": tick_start,
                    "delay": args.delay,
                    "reg_target": reg,
                    "bit_index": args.bit_index,
                    "num_bits": args.num_bits,
                    "fault_string": fault_string,
                },
                "pc": f"0x{g['pc']:x}",
            }
            if has_translation:
                out_obj["physical_address"] = (f"0x{pa:x}" if pa is not None else None)
            out_obj["score"] = round(float(g["score"]), 2)
            out_obj["reasons"] = g["reasons"]
            out_obj["other_ticks"] = g["other_ticks"]
            if args.nop_info:
                out_obj["nop"] = nop_meta
            if args.flip_instruction:
                out_obj["flip"] = flip_meta
            out_list.append(out_obj)

        if args.debug:
            # how many unique (pc,reg) before topk
            full_groups_count = len(dedup_by_pc_reg(tick_level, keep_other_ticks=0))
            print(f"[debug] Unique groups (pc,reg) before topk: {full_groups_count}")
            print(f"[debug] Output groups after topk={args.topk}: {len(out_list)}")

    else:
        # No pc-reg dedup: keep tick-level, topk directly
        tick_level = tick_level[: args.topk]
        out_list = []
        for cand_idx, c in enumerate(tick_level, start=1):
            fault_string = f"{args.mode},{args.first_delay},{c.tick},{args.delay},{c.reg},{args.bit_index},{args.num_bits}"

            nop_meta = None
            if args.nop_info:
                ins = text_map.get(c.pc)
                if ins:
                    raw = nop_flip_info(ins.enc, ins.size, model=args.nop_model, k=args.nop_max_bits)
                    if raw:
                        multi = None
                        if args.multi_inj:
                            width = int(raw.get("width_bits", ins.size * 8))
                            mask_int = int(raw["diff_mask"], 16)
                            runs = ones_runs(mask_int, width)
                            faults = []
                            for start_bit, run_len in runs:
                                byte_addr, bit_in_byte = compute_byte_bit(c.pc, start_bit)
                                end_bit = start_bit + run_len - 1
                                faults.append({
                                    "insn_bit_range": f"[{int(start_bit)}, {int(end_bit)}]",
                                    "byte_offset": int(byte_addr - c.pc),
                                    "bit_index": int(bit_in_byte),
                                    "num_bits": int(run_len),
                                })
                            multi = {
                                "mem_size": int(ins.size),
                                "min_faults": int(len(runs)),
                                "faults": faults,
                            }
                        nop_meta = format_nop_meta(raw, pc=c.pc, tick_start=c.tick, multi_inj=multi)

            flip_meta = None
            if args.flip_instruction:
                ins = text_map.get(c.pc)
                if ins:
                    infos = flip_feasibility(ins.enc, ins.size, model=args.flip_model, k=args.flip_max_bits)
                    possible = [i for i in infos if i.get("possible")]
                    if possible:
                        flip_meta = [
                            {
                                "flip_kind": i.get("kind"),
                                "description": i.get("desc"),
                                "original": i.get("original"),
                                "mask": i.get("mask"),
                                "target": i.get("new"),
                            }
                            for i in possible
                        ]

            pa = resolve_pa_for_pc_tick(c.pc, c.tick, tr_index) if has_translation else None

            out_obj = {
                "candidate": cand_idx,
                "fault": {
                    "mode": args.mode,
                    "first_delay": args.first_delay,
                    "tick_start": c.tick,
                    "delay": args.delay,
                    "reg_target": c.reg,
                    "bit_index": args.bit_index,
                    "num_bits": args.num_bits,
                    "fault_string": fault_string,
                },
                "pc": f"0x{c.pc:x}",
            }
            if has_translation:
                out_obj["physical_address"] = (f"0x{pa:x}" if pa is not None else None)
            out_obj["score"] = round(float(c.score), 2)
            out_obj["reasons"] = c.reasons
            out_obj["other_ticks"] = []
            if args.nop_info:
                out_obj["nop"] = nop_meta
            if args.flip_instruction:
                out_obj["flip"] = flip_meta
            out_list.append(out_obj)

        if args.debug:
            print(f"[debug] Output tick-level candidates after topk={args.topk}: {len(out_list)}")

    args.out.write_text(json.dumps(out_list, indent=2), encoding="utf-8")

    if args.gen_faults:
        faults_out = args.faults_out
        if faults_out is None:
            faults_out = args.out.with_suffix(args.out.suffix + ".faults")
        fault_lines = build_fault_file_lines(out_list, tick_advance=args.tick_advance)
        faults_out.write_text("\n".join(fault_lines), encoding="utf-8")
        print(f"[+] fault file generated: {faults_out} (tick advance={args.tick_advance})")

    print(f"[+] .text instructions parsed: {len(text_map)}")
    print(f"[+] trace1 events parsed: {len(trace1)} ; decoded in .text: {len(evs1)}")
    if args.trace2 is not None:
        print("[+] trace2 provided: divergence bonus enabled")
    if dedup_pc_reg:
        print("[+] output mode: dedup by (pc,reg) with other_ticks")
    else:
        print("[+] output mode: tick-level (no pc-reg dedup)")
    print(f"[+] ranked candidates written: {len(out_list)} -> {args.out}")


if __name__ == "__main__":
    main()

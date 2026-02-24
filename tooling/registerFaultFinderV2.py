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
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from elftools.elf.elffile import ELFFile


# -----------------------------
# Optional: instruction-skip (NOP) feasibility
# -----------------------------

NOP32 = 0x00000013  # addi x0, x0, 0
NOP16 = 0x0001      # c.nop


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

TRACE_RE = re.compile(r"^\s*(\d+):?.*?(0x[0-9a-fA-F]+)")


def parse_exec_trace(trace_path: Path) -> List[Tuple[int, int]]:
    """Return [(tick, pc), ...] from a gem5 exec-like trace."""
    out: List[Tuple[int, int]] = []
    with trace_path.open("r", errors="ignore") as f:
        for line in f:
            m = TRACE_RE.search(line)
            if not m:
                continue
            tick = int(m.group(1))
            pc = int(m.group(2), 16)
            out.append((tick, pc))
    return out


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
    nop_weight: float,
    nop_model: str,
    nop_max_bits: int,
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

    for i, e in enumerate(evs):
        if not e.is_branch:
            continue

        regs: List[int] = []
        if e.br_rs1 is not None:
            regs.append(e.br_rs1)
        if e.br_rs2 is not None:
            regs.append(e.br_rs2)

        for r in regs:
            if r == 0 and not include_x0:
                continue
            add_candidate(best, e.tick, e.pc, f"x{r}", 2.0, "branch-operand")
            cnt_branch_operand_emits += 1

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

        if in_div_window(i):
            add_candidate(best, e.tick, e.pc, f"x{e.rd}", 2.0, "near-divergence")

    out = list(best.values())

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

    ap.add_argument("--out", type=Path, default=Path("ranked_injection_points.json"), help="Output JSON file")
    ap.add_argument("--topk", type=int, default=500, help="Keep only top-k candidates in output")
    ap.add_argument("--lookahead", type=int, default=64, help="Lookahead window for write-before-use")
    ap.add_argument("--div-window", type=int, default=512, help="How many executed instructions before divergence get 'near-divergence' bonus")
    ap.add_argument("--include-x0", action="store_true", help="Include x0 as a possible injection register (default: excluded)")
    ap.add_argument("--debug", action="store_true", help="Print quick debug stats")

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

    ap.add_argument("--dump-nop-exec", type=Path, default=None,
                    help="Write a fault-file with memory injections for executed PCs that are NOP-possible (single-injection only, requires nop-model=exact and a non-null exact_run).")
    ap.add_argument("--nop-exec-max-ticks", type=int, default=1,
                    help="Max ticks to emit per (pc) in --dump-nop-exec (default: 1).")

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
    if args.nop_exec_max_ticks <= 0:
        raise SystemExit("--nop-exec-max-ticks must be >= 1")

    # Compute dedup boolean
    dedup_pc_reg = (not args.no_dedup_pc_reg)

    text_map = build_text_map(args.elf)

    trace1 = parse_exec_trace(args.trace)
    evs1 = build_exec_events(trace1, text_map)

    # Optional: dump executed NOP-possible (single-injection exact model) as memory-fault lines.
    if args.dump_nop_exec is not None:
        pc_to_ticks: Dict[int, List[int]] = {}
        for e in evs1:
            pc_to_ticks.setdefault(e.pc, []).append(e.tick)

        lines: List[str] = []
        for pc, ticks in pc_to_ticks.items():
            ins = text_map.get(pc)
            if not ins:
                continue
            info = nop_flip_info(ins.enc, ins.size, model=args.nop_model, k=args.nop_max_bits)
            if not info or not info.get("possible"):
                continue

            run = info.get("exact_run") if isinstance(info.get("exact_run"), dict) else None
            start_bit = run.get("start_bit") if run else None
            run_len = run.get("run_len") if run else None
            if start_bit is None or run_len is None:
                # Not representable as a single consecutive run => cannot be one memory-fault line.
                continue

            byte_addr, bit_in_byte = compute_byte_bit(pc, int(start_bit))
            for tick in ticks[: args.nop_exec_max_ticks]:
                # Memory fault line; include mem_size to minimize unintended neighboring modification.
                line = f"M{args.mode},{args.first_delay},{tick},{args.delay},0x{byte_addr:x},{bit_in_byte},{int(run_len)},{ins.size}"
                lines.append(line)

        args.dump_nop_exec.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
        print(f"[+] dumped executed NOP-possible memory faults: {len(lines)} -> {args.dump_nop_exec}")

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
        nop_weight=args.nop_weight,
        nop_model=args.nop_model,
        nop_max_bits=args.nop_max_bits,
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
        for g in grouped:
            reg = g["reg"]
            tick_start = g["tick_start"]
            fault_string = f"{args.mode},{args.first_delay},{tick_start},{args.delay},{reg},{args.bit_index},{args.num_bits}"

            nop_meta = None
            if args.nop_info:
                ins = text_map.get(g["pc"])
                if ins:
                    nop_meta = nop_flip_info(ins.enc, ins.size, model=args.nop_model, k=args.nop_max_bits)
                    if nop_meta and args.multi_inj:
                        # Minimal set of consecutive-bit faults to realize the diff mask exactly.
                        width = int(nop_meta.get("width_bits", ins.size * 8))
                        mask_int = int(nop_meta["diff_mask"], 16)
                        runs = ones_runs(mask_int, width)
                        multi_faults = []
                        for start_bit, run_len in runs:
                            byte_addr, bit_in_byte = compute_byte_bit(g["pc"], start_bit)
                            fault_line = f"M{args.mode},{args.first_delay},{tick_start},{args.delay},0x{byte_addr:x},{bit_in_byte},{run_len},{ins.size}"
                            multi_faults.append({
                                "tick_start": tick_start,
                                "pc": f"0x{g['pc']:x}",
                                "insn_bit_range": [start_bit, start_bit + run_len - 1],
                                "mem_address": f"0x{byte_addr:x}",
                                "mem_size": ins.size,
                                "bit_index": bit_in_byte,
                                "num_bits": run_len,
                                "fault_string": fault_line,
                            })
                        nop_meta = {
                            **nop_meta,
                            "multi_inj": {
                                "min_faults": len(runs),
                                "faults": multi_faults,
                            },
                        }

            out_list.append({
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
                "score": g["score"],
                "reasons": g["reasons"],
                "other_ticks": g["other_ticks"],
                **({"nop": nop_meta} if args.nop_info else {}),
            })

        if args.debug:
            # how many unique (pc,reg) before topk
            full_groups_count = len(dedup_by_pc_reg(tick_level, keep_other_ticks=0))
            print(f"[debug] Unique groups (pc,reg) before topk: {full_groups_count}")
            print(f"[debug] Output groups after topk={args.topk}: {len(out_list)}")

    else:
        # No pc-reg dedup: keep tick-level, topk directly
        tick_level = tick_level[: args.topk]
        out_list = []
        for c in tick_level:
            fault_string = f"{args.mode},{args.first_delay},{c.tick},{args.delay},{c.reg},{args.bit_index},{args.num_bits}"

            nop_meta = None
            if args.nop_info:
                ins = text_map.get(c.pc)
                if ins:
                    nop_meta = nop_flip_info(ins.enc, ins.size, model=args.nop_model, k=args.nop_max_bits)
                    if nop_meta and args.multi_inj:
                        width = int(nop_meta.get("width_bits", ins.size * 8))
                        mask_int = int(nop_meta["diff_mask"], 16)
                        runs = ones_runs(mask_int, width)
                        multi_faults = []
                        for start_bit, run_len in runs:
                            byte_addr, bit_in_byte = compute_byte_bit(c.pc, start_bit)
                            fault_line = f"M{args.mode},{args.first_delay},{c.tick},{args.delay},0x{byte_addr:x},{bit_in_byte},{run_len},{ins.size}"
                            multi_faults.append({
                                "tick_start": c.tick,
                                "pc": f"0x{c.pc:x}",
                                "insn_bit_range": [start_bit, start_bit + run_len - 1],
                                "mem_address": f"0x{byte_addr:x}",
                                "mem_size": ins.size,
                                "bit_index": bit_in_byte,
                                "num_bits": run_len,
                                "fault_string": fault_line,
                            })
                        nop_meta = {
                            **nop_meta,
                            "multi_inj": {
                                "min_faults": len(runs),
                                "faults": multi_faults,
                            },
                        }

            out_list.append({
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
                "score": c.score,
                "reasons": c.reasons,
                "other_ticks": [],
                **({"nop": nop_meta} if args.nop_info else {}),
            })

        if args.debug:
            print(f"[debug] Output tick-level candidates after topk={args.topk}: {len(out_list)}")

    args.out.write_text(json.dumps(out_list, indent=2), encoding="utf-8")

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

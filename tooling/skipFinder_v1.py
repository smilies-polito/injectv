#!/usr/bin/env python3

"""
RISC-V Instruction Skip Fault File Generator for gem5

Generates gem5 fault file entries in format:

M1,0,<tick>,0,<address>,<bit_index>,<num_bits>

Fixes:
- Excludes already-NOP instructions
- Prevents zero-length bit flips
- Ensures only valid fault injections are emitted

Dependencies:
    pip install pyelftools
"""

import argparse
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from collections import defaultdict

from elftools.elf.elffile import ELFFile


NOP32 = 0x00000013  # addi x0, x0, 0
NOP16 = 0x0001      # c.nop


# --------------------------------------------------------------------------
# Data structures
# --------------------------------------------------------------------------

@dataclass
class TextInstr:
    addr: int
    size: int
    encoding: int


@dataclass
class FlipSolution:
    addr: int
    size: int
    flips: Tuple[int, int]


# --------------------------------------------------------------------------
# ELF parsing
# --------------------------------------------------------------------------

def instr_length_from_le_bytes(b: bytes) -> int:
    val = int.from_bytes(b[:2], byteorder='little', signed=False)
    return 2 if (val & 0b11) != 0b11 else 4


def parse_text_instructions(text_bytes: bytes, text_addr: int) -> List[TextInstr]:

    i = 0
    addr = text_addr
    out = []

    while i < len(text_bytes):
        size = instr_length_from_le_bytes(text_bytes[i:i+2])
        chunk = text_bytes[i:i+size]

        if len(chunk) < size:
            break

        enc = int.from_bytes(chunk, byteorder='little', signed=False)

        out.append(TextInstr(
            addr=addr,
            size=size,
            encoding=enc
        ))

        i += size
        addr += size

    return out


# --------------------------------------------------------------------------
# gem5 trace parsing
# --------------------------------------------------------------------------

def parse_gem5_exec_trace(trace_path: Path) -> Dict[int, List[int]]:
    pc_ticks = defaultdict(list)

    regex = re.compile(r'^\s*(\d+).*?(0x[0-9a-fA-F]+)')

    with trace_path.open() as f:
        for line in f:
            m = regex.search(line)
            if not m:
                continue

            tick = int(m.group(1))
            pc = int(m.group(2), 16)
            pc_ticks[pc].append(tick)

    return pc_ticks


# --------------------------------------------------------------------------
# Bit flip logic (FIXED)
# --------------------------------------------------------------------------

def is_consecutive_ones_mask(mask: int, width: int, k: int) -> Optional[Tuple[int, int]]:
    """
    Returns (start_bit, length) if mask can be represented as <=k consecutive 1s.
    Returns None otherwise.

    IMPORTANT FIX:
    - If mask == 0 → return None (already a NOP, no fault needed)
    """

    if mask == 0:
        return None  # <-- FIX: exclude already-NOP instructions

    mask &= (1 << width) - 1

    # Find least significant set bit
    s = (mask & -mask).bit_length() - 1

    shifted = mask >> s
    m = shifted.bit_length()

    # Check if shifted is exactly consecutive ones
    if shifted != (1 << m) - 1:
        return None

    if 1 <= m <= k and s + m <= width:
        return (s, m)

    return None


def analyze(instructions: List[TextInstr], k: int) -> List[FlipSolution]:
    results = []

    for ins in instructions:

        if ins.size == 4:
            target = NOP32
            width = 32
        else:
            target = NOP16
            width = 16

        mask = ins.encoding ^ target
        pos = is_consecutive_ones_mask(mask, width, k)

        if pos is None:
            continue

        results.append(
            FlipSolution(
                addr=ins.addr,
                size=ins.size,
                flips=pos
            )
        )

    return results


# --------------------------------------------------------------------------
# Memory bit computation
# --------------------------------------------------------------------------

def compute_byte_bit(pc: int, bit_start: int):
    byte_addr = pc + (bit_start // 8)
    bit_in_byte = bit_start % 8
    return byte_addr, bit_in_byte


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------

def main():

    ap = argparse.ArgumentParser()
    ap.add_argument("elf", type=Path)
    ap.add_argument("--k", type=int, required=True)
    ap.add_argument("--trace", type=Path, required=True)
    ap.add_argument("--out", type=Path, default=Path("fault_file.txt"))

    args = ap.parse_args()

    # -------------------- Load ELF --------------------
    with args.elf.open('rb') as f:
        elf = ELFFile(f)
        text_sec = elf.get_section_by_name('.text')

        if not text_sec:
            raise SystemExit("No .text section found")

        text_bytes = text_sec.data()
        text_addr = text_sec['sh_addr']

    instructions = parse_text_instructions(text_bytes, text_addr)
    static_candidates = analyze(instructions, args.k)

    print(f"Static NOP-convertible instructions: {len(static_candidates)}")

    # -------------------- Parse Trace --------------------
    exec_map = parse_gem5_exec_trace(args.trace)

    # -------------------- Generate Fault File --------------------
    lines = []

    for candidate in static_candidates:

        if candidate.addr not in exec_map:
            continue

        flip_start, flip_length = candidate.flips

        # Safety guard (should not trigger anymore)
        if flip_length == 0:
            continue

        for tick in exec_map[candidate.addr]:

            byte_addr, bit_in_byte = compute_byte_bit(candidate.addr, flip_start)

            line = f"M1,0,{tick},0,0x{byte_addr:x},{bit_in_byte},{flip_length}"
            lines.append(line)

    print(f"Execution-aware fault injections: {len(lines)}")

    # Write fault file
    with args.out.open("w") as f:
        for l in lines:
            f.write(l + "\n")

    print(f"Fault file written to: {args.out}")


if __name__ == "__main__":
    main()


#!/usr/bin/env python3

""" Tool structure : 
- .o file as imput 
- objdump the content 
- given the number of bits for a fault specified find locs for NOP injection (convert instruction to NOP)
- iterate and return all possible fault scenarios that would result in a instruction skip 
- generate fault description for each and every one 
    - instruction target
    - bit target 
    - reg target (class + number ) 
    - 

"""


"""
Find instructions in a RISC‑V ELF object that can be turned into a NOP by flipping
at most K consecutive bits.

- Supports RV32/64, with optional compressed (RVC) 16‑bit instructions.
- Targets these NOP encodings:
    * 32‑bit: 0x00000013  (ADDI x0, x0, 0)
    * 16‑bit: 0x0001      (C.NOP)
- Reads the .text section directly from the ELF and (optionally) augments results
  with disassembly from `riscv64-unknown-elf-objdump` if available.
- Also extracts and reports basic info about the `.data` section (size, SHA256)
  and can dump it to a file for inspection.

Output: a table printed to stdout and a CSV file with rows for each instruction
that can be turned into a NOP by flipping ≤K consecutive bits.

Usage:
    python riscv_nop_flip_finder.py path/to/file.o  --k 3 [--dump-data data.bin]

Dependencies:
    pip install pyelftools

Notes:
- The consecutive‑bit flip model checks whether the XOR mask between the original
  instruction and the target NOP encoding is representable as a run of M ones
  (1 ≤ M ≤ K) shifted to any position within the instruction width.
- Bit numbering in reports is little‑endian within the instruction word/halfword:
  bit 0 is the least‑significant bit of the instruction encoding as stored.
- Field mapping for the 32‑bit ADDI NOP and 16‑bit C.NOP is included to hint
  which register field(s) those flips would affect (rd/rs1), plus opcode/funct/imm.
"""

#from __future__ import annotations
import argparse
import csv
import hashlib
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from elftools.elf.elffile import ELFFile

NOP32 = 0x00000013  # addi x0, x0, 0
NOP16 = 0x0001      # c.nop

@dataclass
class TextInstr:
    addr: int
    size: int          # 2 or 4
    encoding: int      # integer value of the instruction (LSB at bit 0)
    asm: Optional[str] # optional disassembly line

@dataclass
class FlipSolution:
    addr: int
    size: int
    original_hex: str
    target_hex: str
    flips: Tuple[int, int]  # (start_bit, length)
    bits_mask_hex: str
    fields_touched: List[str]
    asm: Optional[str]

# --- Utility: determine instruction length (2 vs 4) per RISC-V spec ---
# If bits[1:0] != 0b11, it's a 16-bit compressed instruction; else 32-bit.

def instr_length_from_le_bytes(b: bytes) -> int:
    val = int.from_bytes(b[:2], byteorder='little', signed=False)
    return 2 if (val & 0b11) != 0b11 else 4

# --- Extract sections ---

def read_section(elf: ELFFile, name: str) -> Optional[bytes]:
    sec = elf.get_section_by_name(name)
    if not sec:
        return None
    return sec.data()

# --- Disassemble (optional) ---

def try_objdump_disasm(path: Path) -> Dict[int, str]:
    """Return a mapping: address -> assembly line ("mnemonic operands").
    Uses riscv64-unknown-elf-objdump if available. Best-effort parsing.
    """
    exe = shutil.which("riscv64-unknown-elf-objdump") or shutil.which("riscv64-linux-gnu-objdump") or shutil.which("objdump")
    if not exe:
        return {}
    try:
        out = subprocess.check_output([exe, "-d", "-w", "-M", "no-aliases", str(path)], text=True, stderr=subprocess.DEVNULL)
    except Exception:
        return {}

    mapping: Dict[int, str] = {}
    for line in out.splitlines():
        # Typical line formats:
        #  0000000000000000 <_start>:
        #     0:	13000000 	addi	x0,x0,0
        #     2:	0001     	c.nop
        line = line.strip()
        if not line or line.endswith(":"):
            continue
        # Find address prefix ending with ':'
        if ':' in line:
            try:
                addr_str, rest = line.split(':', 1)
                addr = int(addr_str.strip(), 16)
                # After bytes, there is a tab then mnemonic
                parts = rest.split('\t')
                if len(parts) >= 2:
                    asm = parts[-1].strip()
                    if asm:
                        mapping[addr] = asm
            except Exception:
                continue
    return mapping

# --- Enumerate instructions from .text bytes ---

def parse_text_instructions(text_bytes: bytes, text_addr: int, disasm: Dict[int, str]) -> List[TextInstr]:
    i = 0
    addr = text_addr
    out: List[TextInstr] = []
    n = len(text_bytes)
    while i < n:
        size = instr_length_from_le_bytes(text_bytes[i:i+2])
        if size not in (2, 4):
            break
        chunk = text_bytes[i:i+size]
        if len(chunk) < size:
            break
        enc = int.from_bytes(chunk, byteorder='little', signed=False)
        out.append(TextInstr(addr=addr, size=size, encoding=enc, asm=disasm.get(addr)))
        i += size
        addr += size
    return out

# --- Consecutive-bit flip feasibility ---

def is_consecutive_ones_mask(mask: int, width: int, k: int) -> Optional[Tuple[int, int]]:
    """If mask can be expressed as ((1<<m)-1) << s with 1<=m<=k and s+m<=width,
    return (s, m). Otherwise return None.
    """
    if mask == 0:
        return (0, 0)  # nothing to flip
    # Trim to width
    mask &= (1 << width) - 1
    # Find first 1
    s = (mask & -mask).bit_length() - 1  # index of least significant 1
    # Shift down
    shifted = mask >> s
    # Now shifted must be of the form 2^m - 1
    m = shifted.bit_length()
    if m == 0:
        return None
    if shifted != (1 << m) - 1:
        return None
    if m <= k and s + m <= width:
        return (s, m)
    return None

# --- Field mapping helpers for reporting ---

# 32-bit ADDI fields (NOP target):
# imm[11:0]=bits[31:20], rs1=bits[19:15], funct3=bits[14:12], rd=bits[11:7], opcode=bits[6:0]
FIELDS_32 = {
    "imm[31:20]": (20, 12),
    "rs1[19:15]": (15, 5),
    "funct3[14:12]": (12, 3),
    "rd[11:7]": (7, 5),
    "opcode[6:0]": (0, 7),
}

# 16-bit C.NOP fields:
# [15:13]=funct3, [12]=imm5, [11:7]=rs1/rd, [6:2]=imm[4:0], [1:0]=opcode
FIELDS_16 = {
    "funct3[15:13]": (13, 3),
    "imm[12]": (12, 1),
    "rd/rs1[11:7]": (7, 5),
    "imm[6:2]": (2, 5),
    "opcode[1:0]": (0, 2),
}

def fields_affected(start: int, length: int, is32: bool) -> List[str]:
    fields = FIELDS_32 if is32 else FIELDS_16
    touched: List[str] = []
    s = start
    e = start + length - 1 if length > 0 else start - 1  # inclusive end; none if length=0
    for name, (fb, flen) in fields.items():
        fe = fb + flen - 1
        if length == 0:
            # nothing touched
            continue
        if not (e < fb or s > fe):
            touched.append(name)
    # Annotate likely register fields prominently if present
    return touched

# --- Analysis ---

def analyze(instructions: List[TextInstr], k: int) -> List[FlipSolution]:
    results: List[FlipSolution] = []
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
        start, length = pos
        fields = fields_affected(start, length, is32=(ins.size == 4))
        results.append(
            FlipSolution(
                addr=ins.addr,
                size=ins.size,
                original_hex=f"0x{ins.encoding:0{ins.size*2}x}",
                target_hex=f"0x{target:0{ins.size*2}x}",
                flips=(start, length),
                bits_mask_hex=f"0x{mask:0{ins.size*2}x}",
                fields_touched=fields,
                asm=ins.asm,
            )
        )
    return results

# --- Reporting ---

def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def write_csv(path: Path, rows: List[FlipSolution]) -> None:
    with path.open('w', newline='') as f:
        w = csv.writer(f)
        w.writerow([
            'address', 'size_bytes', 'original', 'target', 'flip_start_bit', 'flip_length', 'diff_mask', 'fields_touched', 'asm'
        ])
        for r in rows:
            w.writerow([
                f"0x{r.addr:x}", r.size, r.original_hex, r.target_hex,
                r.flips[0], r.flips[1], r.bits_mask_hex, ";".join(r.fields_touched), r.asm or ''
            ])


def main():
    ap = argparse.ArgumentParser(description="Find RISC-V instructions convertible to NOP via ≤K consecutive bit flips.")
    ap.add_argument('elf', type=Path, help='Path to RISC-V ELF object (.o / .elf)')
    ap.add_argument('--k', type=int, required=True, help='Max number of consecutive bits that can be flipped')
    ap.add_argument('--dump-data', type=Path, default=None, help='Optional path to dump the .data section bytes')
    ap.add_argument('--csv', type=Path, default=Path('nop_flip_candidates.csv'), help='Output CSV path')
    args = ap.parse_args()

    with args.elf.open('rb') as f:
        elf = ELFFile(f)
        text_sec = elf.get_section_by_name('.text')
        if not text_sec:
            raise SystemExit('No .text section found')
        text_bytes = text_sec.data()
        text_addr = text_sec['sh_addr']

        data_bytes = read_section(elf, '.data') or b''
        bss_sec = elf.get_section_by_name('.bss')
        bss_size = bss_sec.data_size if bss_sec else 0

    if args.dump_data and data_bytes:
        args.dump_data.write_bytes(data_bytes)

    # Optional disassembly map
    disasm_map = try_objdump_disasm(args.elf)

    instructions = parse_text_instructions(text_bytes, text_addr, disasm_map)
    results = analyze(instructions, args.k)

    # Print summary
    print(f"Analyzed {len(instructions)} instruction(s) from .text (base 0x{text_addr:x}).")
    print(f".data: {len(data_bytes)} bytes; SHA256={sha256(data_bytes) if data_bytes else 'n/a'}")
    print(f".bss:  {bss_size} bytes")
    print()
    if not results:
        print("No candidates found that can become NOP with ≤K consecutive bit flips.")
    else:
        print("Candidates (address, size, flips, fields, original -> target, [asm]):")
        for r in results:
            start, length = r.flips
            fields = ', '.join(r.fields_touched) if r.fields_touched else '(none)'
            asm = f" [{r.asm}]" if r.asm else ''
            print(f" - 0x{r.addr:x}: {r.size}-byte, flip bits [{start}:{start+length-1}], fields {fields}, {r.original_hex} -> {r.target_hex}{asm}")

    write_csv(args.csv, results)
    print(f"\nWrote CSV to: {args.csv}")

    # Guidance about which register would be 'targeted':
    # If fields_touched includes rd/rs1, then those flips are in the register index field(s)
    # that must become x0 (zero). For 32-bit ADDI NOP: rd and rs1 must be x0.
    # For 16-bit C.NOP: rd/rs1 must be x0.

if __name__ == '__main__':
    main()


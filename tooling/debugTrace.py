#!/usr/bin/env python3
import argparse
import re
import subprocess

def parse_trace_line(line):
    parts = line.strip().split()
    if not parts:
        return None
    tick = parts[0].rstrip(':')
    for p in parts:
        if p.startswith("0x"):
            pc = re.match(r"(0x[0-9a-fA-F]+)", p)
            if pc:
                return tick, pc.group(1)
    return None

def batch_resolve(binary, pcs):
    """Run addr2line once for a batch of PCs."""
    result = subprocess.run(
        ["riscv64-linux-gnu-addr2line", "-f", "-e", binary] + list(pcs),
        text=True,
        capture_output=True,
        check=True
    )
    lines = result.stdout.strip().split("\n")
    resolved = {}
    for i, pc in enumerate(pcs):
        func = lines[2*i] if 2*i < len(lines) else "??"
        fileline = lines[2*i+1] if 2*i+1 < len(lines) else "??"
        resolved[pc] = (func, fileline)
    return resolved

def main():
    parser = argparse.ArgumentParser(
        description="Filter gem5 ExecAll log for specific function(s)"
    )
    parser.add_argument("trace", help="Path to ExecAll log file")
    parser.add_argument("binary", help="Path to RISC-V binary with symbols")
    parser.add_argument(
        "--function", "-f", action="append", required=True,
        help="Function name(s) to search for (can be repeated)"
    )
    args = parser.parse_args()

    functions_to_find = set(args.function)

    # Collect PCs from the trace
    tick_pc = []
    pcs = []
    with open(args.trace, "r") as f:
        for line in f:
            if "@kernel" in line:
                continue  # skip kernel instructions
            parsed = parse_trace_line(line)
            if parsed:
                tick, pc = parsed
                tick_pc.append((tick, pc))
                pcs.append(pc)

    # Deduplicate PCs for efficiency
    unique_pcs = list(dict.fromkeys(pcs))
    pc_to_symbol = batch_resolve(args.binary, unique_pcs)

    # Print only matches
    for tick, pc in tick_pc:
        func, fileline = pc_to_symbol.get(pc, ("??", "??"))
        if func and any(target in func for target in functions_to_find):
            print(f"{tick} {pc} -> {func} ({fileline})")

if __name__ == "__main__":
    main()


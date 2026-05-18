#!/usr/bin/env python3
"""Lookup guest virtual->physical translations inside a gem5 va2pa log.

This script is designed to work with logs that contain lines like:
  <tick>: ...mmu.dtb: translate(vaddr=0x..., vpn=0x..., asid=0x...): 0x<PADDR>

It can search by physical address (exact), by page (4K-aligned), by range,
or by hex prefix.

Examples:
  python tooling/va2pa_lookup.py --log path/to/va2pa.log --pa 0x101507629
  python tooling/va2pa_lookup.py --log path/to/va2pa.log --pa 0x101507629 --page
  python tooling/va2pa_lookup.py --log path/to/va2pa.log --prefix 0x101507
  python tooling/va2pa_lookup.py --log path/to/va2pa.log --range 0x101507000:0x101508000
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional, Tuple


TRANSLATE_RE = re.compile(
    r"^(?P<tick>\d+):\s+.*?\.mmu\.(?P<tlb>itb|dtb):\s+translate\(vaddr=0x(?P<vaddr>[0-9a-fA-F]+),\s+vpn=0x(?P<vpn>[0-9a-fA-F]+),\s+asid=0x(?P<asid>[0-9a-fA-F]+)\):\s+0x(?P<paddr>[0-9a-fA-F]+)\s*$",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Translation:
    tick: int
    tlb: str
    vaddr: int
    vpn: int
    asid: int
    paddr: int
    paddr_str: str


def _parse_int_auto(value: str) -> int:
    value = value.strip()
    if not value:
        raise ValueError("empty value")
    return int(value, 0)


def _parse_range(spec: str) -> Tuple[int, int]:
    """Parse ranges like '0x100:0x200' (inclusive start, exclusive end)."""
    spec = spec.strip()
    if ":" not in spec:
        raise ValueError("range must be START:END")
    start_s, end_s = spec.split(":", 1)
    start = _parse_int_auto(start_s)
    end = _parse_int_auto(end_s)
    if end < start:
        raise ValueError("END must be >= START")
    return start, end


def _auto_find_default_log(search_root: Path) -> Optional[Path]:
    candidates = list(search_root.glob("**/va2pa.log"))
    if not candidates:
        return None
    # Prefer deterministic order
    candidates.sort()
    return candidates[0]


def _iter_lines(path: Path) -> Iterable[str]:
    # Use errors='replace' to survive occasional binary junk.
    with path.open("r", encoding="utf-8", errors="replace") as f:
        for line in f:
            yield line.rstrip("\n")


def _try_parse_translation(line: str) -> Optional[Translation]:
    m = TRANSLATE_RE.match(line)
    if m:
        tick = int(m.group("tick"))
        tlb = m.group("tlb").lower()
        vaddr = int(m.group("vaddr"), 16)
        vpn = int(m.group("vpn"), 16)
        asid = int(m.group("asid"), 16)
        paddr_str = m.group("paddr")
        paddr = int(paddr_str, 16)
        return Translation(
            tick=tick,
            tlb=tlb,
            vaddr=vaddr,
            vpn=vpn,
            asid=asid,
            paddr=paddr,
            paddr_str=paddr_str,
        )

    # Fallback: very cheap parse, in case the path prefix differs.
    if "translate(vaddr=" not in line or "):" not in line:
        return None
    try:
        # Extract tick
        tick_part, rest = line.split(":", 1)
        tick_part = tick_part.strip()
        if not tick_part.isdigit():
            return None
        tick = int(tick_part)

        tlb = "itb" if ".mmu.itb:" in line else ("dtb" if ".mmu.dtb:" in line else "")
        if not tlb:
            return None

        # Extract paddr token after '):'
        after = line.rsplit("):", 1)[1].strip()
        if after.lower().startswith("0x"):
            after = after[2:]
        paddr_str = after.split()[0]
        paddr = int(paddr_str, 16)

        # Extract vaddr/vpn/asid from the parentheses
        inside = line.split("translate(", 1)[1]
        inside = inside.split(")", 1)[0]
        # inside: vaddr=0x..., vpn=0x..., asid=0x...
        parts = {k.strip(): v.strip() for k, v in (p.split("=", 1) for p in inside.split(","))}
        vaddr_s = parts.get("vaddr")
        vpn_s = parts.get("vpn")
        asid_s = parts.get("asid")
        if not (vaddr_s and vpn_s and asid_s):
            return None
        vaddr = int(vaddr_s, 0)
        vpn = int(vpn_s, 0)
        asid = int(asid_s, 0)

        return Translation(
            tick=tick,
            tlb=tlb,
            vaddr=vaddr,
            vpn=vpn,
            asid=asid,
            paddr=paddr,
            paddr_str=paddr_str,
        )
    except Exception:
        return None


def _match_translation(
    tr: Translation,
    pa: Optional[int],
    page: bool,
    pa_range: Optional[Tuple[int, int]],
    prefix: Optional[str],
) -> bool:
    if pa is not None:
        if page:
            if (tr.paddr & ~0xFFF) != (pa & ~0xFFF):
                return False
        else:
            if tr.paddr != pa:
                return False

    if pa_range is not None:
        start, end = pa_range
        if not (start <= tr.paddr < end):
            return False

    if prefix is not None:
        pref = prefix.lower().strip()
        if pref.startswith("0x"):
            pref = pref[2:]
        # Compare against the literal hex printed in the log (preserves any width/zeros)
        if not tr.paddr_str.lower().startswith(pref):
            return False

    # At least one criterion must be set
    return True


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        description="Search a gem5 va2pa.log for a given physical address and show the corresponding vaddr + context.",
    )
    parser.add_argument(
        "address",
        nargs="?",
        default=None,
        help="Physical address to find (positional alternative to --pa), e.g. 0x101507629",
    )
    parser.add_argument(
        "log",
        nargs="?",
        default=None,
        help="Path to va2pa.log (positional alternative to --log)",
    )
    parser.add_argument(
        "--log",
        dest="log_path",
        type=str,
        default=None,
        help="Path to va2pa.log (default: auto-find first '**/va2pa.log' under CWD)",
    )
    parser.add_argument(
        "--pa",
        "--paddr",
        dest="pa",
        type=str,
        default=None,
        help="Physical address to find (e.g. 0x101507629)",
    )
    parser.add_argument(
        "--page",
        action="store_true",
        help="Match only by 4K page (ignore low 12 bits of PA)",
    )
    parser.add_argument(
        "--range",
        dest="pa_range",
        type=str,
        default=None,
        help="Physical address range START:END (END exclusive), e.g. 0x101507000:0x101508000",
    )
    parser.add_argument(
        "--prefix",
        dest="prefix",
        type=str,
        default=None,
        help="Hex prefix match for PA as printed in log, e.g. 0x101507",
    )
    parser.add_argument(
        "--context-before",
        type=int,
        default=3,
        help="How many lines of context to print before a match (default: 3)",
    )
    parser.add_argument(
        "--context-after",
        type=int,
        default=2,
        help="How many lines of context to print after a match (default: 2)",
    )
    parser.add_argument(
        "--max-matches",
        type=int,
        default=50,
        help="Stop after this many matches (default: 50)",
    )
    parser.add_argument(
        "--tsv",
        action="store_true",
        help="Print only parsed fields as TSV (no raw context)",
    )

    args = parser.parse_args(argv)

    # Positional conveniences.
    if args.pa is None and args.address is not None:
        args.pa = args.address
    if args.log_path is None and args.log is not None:
        args.log_path = args.log

    if args.pa is None and args.pa_range is None and args.prefix is None:
        parser.error("You must specify at least one of --pa/--range/--prefix")

    log_path = Path(args.log_path) if args.log_path else _auto_find_default_log(Path.cwd())
    if log_path is None:
        parser.error("Could not auto-find va2pa.log; pass --log PATH")

    if not log_path.exists():
        parser.error(f"Log file not found: {log_path}")

    pa: Optional[int] = _parse_int_auto(args.pa) if args.pa is not None else None
    pa_range = _parse_range(args.pa_range) if args.pa_range else None

    # If user requested page-match but didn't pass --pa, it's ambiguous.
    if args.page and pa is None:
        parser.error("--page requires --pa")

    ctx_before = max(0, int(args.context_before))
    ctx_after = max(0, int(args.context_after))

    before_buf: deque[Tuple[int, str]] = deque(maxlen=ctx_before)
    post_remaining = 0
    matches = 0

    if args.tsv:
        print("tick\ttlb\tvaddr\tvpn\tasid\tpaddr")

    for lineno, line in enumerate(_iter_lines(log_path), start=1):
        tr = _try_parse_translation(line)

        if post_remaining > 0 and not args.tsv:
            print(line)
            post_remaining -= 1
            continue

        if tr is None:
            if not args.tsv:
                before_buf.append((lineno, line))
            continue

        if not _match_translation(tr, pa=pa, page=args.page, pa_range=pa_range, prefix=args.prefix):
            if not args.tsv:
                before_buf.append((lineno, line))
            continue

        matches += 1
        if args.tsv:
            print(
                f"{tr.tick}\t{tr.tlb}\t0x{tr.vaddr:x}\t0x{tr.vpn:x}\t0x{tr.asid:x}\t0x{tr.paddr:x}",
            )
        else:
            print(f"\n=== MATCH {matches} ===")
            print(
                f"line={lineno} tick={tr.tick} tlb={tr.tlb} vaddr=0x{tr.vaddr:x} vpn=0x{tr.vpn:x} asid=0x{tr.asid:x} paddr=0x{tr.paddr:x}",
            )
            if ctx_before:
                print("--- context before ---")
                for lno, l in before_buf:
                    print(l)
            print("--- translate line ---")
            print(line)
            if ctx_after:
                print("--- context after ---")
                post_remaining = ctx_after

        before_buf.clear()

        if matches >= int(args.max_matches):
            break

    if matches == 0 and not args.tsv:
        print("No matches found.", file=sys.stderr)

    return 0 if matches > 0 else 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

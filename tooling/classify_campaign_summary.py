#!/usr/bin/env python3
"""
Reclassify outcomes from campaign_summary.json using VerifyPIN rules.

Rules:
- Canonical NO_EFFECT only when g_countermeasure=0, authenticated is False (0 or 0x55), g_ptc=2.
- SUCCESS for other parsed/non-canonical countermeasure states.
- PARTIAL_SUCCESS(reason) for CRASH/TIMEOUT/HANG/UNKNOWN or missing/unparsable cases.

Outputs:
- Writes a single outcomes file next to each input summary.
- Each entry contains only: tick, address/register, outcome.
"""
import argparse
import json
import os
import re
from collections import Counter, defaultdict

BOOL_FALSE_VALUES = {0, 0x55}

REG_FAULT_RE = re.compile(r"Injecting fault at tick (\d+): reg=([^ ]+)")
MEM_FAULT_RE = re.compile(r"MemoryFault\(address=(0x[0-9a-fA-F]+)")
MEM_TICK_RE = re.compile(r"tickStart=(\d+)")


def parse_authenticated_value(value_str: str) -> int:
    if not value_str:
        return 0
    s = value_str.strip().lower()
    try:
        if any(c in s for c in "abcdef"):
            return int(s, 16)
        dec = int(s, 10)
        # v0 prints 0/1 in decimal; other values likely hex without 0x
        if dec in (0, 1):
            return dec
        return int(s, 16)
    except ValueError:
        return 0


def parse_countermeasure_line(line: str):
    if not line:
        return None
    m_cm = re.search(r"g_countermeasure\s*=\s*(\d+)", line, re.IGNORECASE)
    m_auth = re.search(r"g_authenticated\s*=\s*([0-9a-fA-F]+)", line, re.IGNORECASE)
    m_ptc = re.search(r"g_ptc\s*=\s*(-?\d+)", line, re.IGNORECASE)
    if not (m_cm and m_auth and m_ptc):
        return None
    cm = int(m_cm.group(1))
    auth_raw = parse_authenticated_value(m_auth.group(1))
    ptc = int(m_ptc.group(1))
    return {
        "g_countermeasure": cm,
        "g_authenticated": auth_raw,
        "g_ptc": ptc,
    }


def canonical_no_effect(values: dict) -> bool:
    if not values:
        return False
    return (
        values.get("g_countermeasure") == 0
        and values.get("g_authenticated") in BOOL_FALSE_VALUES
        and values.get("g_ptc") == 2
    )


def classify_run(run: dict):
    status = run.get("status")
    info = {}
    if isinstance(status, list) and status:
        status_code = status[0]
        if len(status) > 1 and isinstance(status[1], dict):
            info = status[1]
    else:
        status_code = status

    if status_code in {"CRASH", "TIMEOUT", "HANG"}:
        return f"PARTIAL_SUCCESS (status={status_code})", {
            "reason": f"status={status_code}",
            "parsed": None,
        }

    cm_line = info.get("countermeasure_line")
    parsed = parse_countermeasure_line(cm_line) if cm_line else None
    if parsed and canonical_no_effect(parsed):
        return "NO_EFFECT", {
            "reason": "canonical_no_effect",
            "parsed": parsed,
        }

    if parsed:
        return "SUCCESS", {
            "reason": "non_canonical_state",
            "parsed": parsed,
        }

    # If we cannot parse values, keep original status if present, else UNKNOWN
    reason = "missing_or_unparsable_countermeasure"
    if status_code and status_code != "NO_EFFECT":
        return f"PARTIAL_SUCCESS (status={status_code})", {
            "reason": f"status={status_code}",
            "parsed": None,
        }
    return f"PARTIAL_SUCCESS ({reason})", {
        "reason": reason,
        "parsed": None,
    }


def extract_injection_params(run: dict):
    fault_args = run.get("fault_args") or {}
    fault_type = fault_args.get("fault_type", "unknown")
    output_log = run.get("output_log", "")

    tick = fault_args.get("tick_start")
    reg_target = fault_args.get("reg_target")
    mem_target = fault_args.get("mem_target")

    if fault_type == "register":
        if tick is None and output_log:
            m = REG_FAULT_RE.search(output_log)
            if m:
                tick = int(m.group(1))
                reg_target = reg_target or m.group(2)
        return {
            "fault_type": fault_type,
            "tick": tick,
            "reg_target": reg_target,
        }

    if fault_type == "memory":
        if tick is None and output_log:
            m = MEM_TICK_RE.search(output_log)
            if m:
                tick = int(m.group(1))
        if mem_target is None and output_log:
            m = MEM_FAULT_RE.search(output_log)
            if m:
                mem_target = m.group(1)
        return {
            "fault_type": fault_type,
            "tick": tick,
            "mem_target": mem_target,
        }

    return {
        "fault_type": fault_type,
        "tick": tick,
        "reg_target": reg_target,
        "mem_target": mem_target,
    }


def iter_summary_paths(paths):
    for p in paths:
        if os.path.isdir(p):
            for root, _, files in os.walk(p):
                for name in files:
                    if name == "campaign_summary.json":
                        yield os.path.join(root, name)
        else:
            yield p


def main():
    parser = argparse.ArgumentParser(description="Reclassify campaign_summary outcomes.")
    parser.add_argument("paths", nargs="+", help="campaign_summary.json files or directories to scan")
    parser.add_argument("--write", action="store_true", help="Write campaign_summary_reclassified.json next to each input")
    args = parser.parse_args()

    overall_counts = Counter()
    type_counts = defaultdict(Counter)

    for summary_path in iter_summary_paths(args.paths):
        if not os.path.exists(summary_path):
            print(f"[skip] not found: {summary_path}")
            continue

        with open(summary_path, "r", encoding="utf-8") as f:
            data = json.load(f)

        outcomes_only = []
        local_counts = Counter()
        local_type_counts = defaultdict(Counter)

        for run in data:
            new_status, detail = classify_run(run)
            fault_type = (run.get("fault_args") or {}).get("fault_type", "unknown")
            local_counts[new_status] += 1
            local_type_counts[fault_type][new_status] += 1

            params = extract_injection_params(run)
            outcome_entry = {
                "tick": params.get("tick"),
                "outcome": new_status,
            }
            if params.get("fault_type") == "memory":
                outcome_entry["address"] = params.get("mem_target")
            else:
                outcome_entry["register"] = params.get("reg_target")
            outcomes_only.append(outcome_entry)

        overall_counts.update(local_counts)
        for ft, cnts in local_type_counts.items():
            type_counts[ft].update(cnts)

        print(f"\nSummary: {summary_path}")
        print("  outcomes:", dict(local_counts))
        for ft, cnts in local_type_counts.items():
            print(f"  {ft}:", dict(cnts))

        if args.write:
            out_path = os.path.join(os.path.dirname(summary_path), "campaign_outcomes.json")
            with open(out_path, "w", encoding="utf-8") as f:
                json.dump(outcomes_only, f, indent=2)
            print(f"  wrote: {out_path}")

    print("\nOverall outcomes:", dict(overall_counts))
    for ft, cnts in type_counts.items():
        print(f"Overall {ft}:", dict(cnts))


if __name__ == "__main__":
    main()

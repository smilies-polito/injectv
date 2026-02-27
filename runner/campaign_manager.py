#!/usr/bin/env python3
# campaign_manager.py
"""
Campaign manager to run prepare/dry-run/golden and multiple fault runs in parallel.

Example workflows:

1) Prepare (boot and golden baseline):
  python3 campaign_manager.py prepare \
    --gem5 ./build/RISCV/gem5.opt \
    --opensbi /path/fw_jump.elf \
    --disk /path/root_disk.img \
    --kernel /path/vmlinux \
    --checkpoint-dir checkpoint_after_boot \
    --outdir m5out_boot

2) Golden (restore but no fault to get baseline timing):
  python3 campaign_manager.py golden \
    --gem5 ./build/RISCV/gem5.opt \
    --checkpoint-dir checkpoint_after_boot ... --outdir golden_run

3) Run random campaign:
  python3 campaign_manager.py random \
    --gem5 ./build/RISCV/gem5.opt \
    --checkpoint-dir checkpoint_after_boot \
    --num-sims 10 \
    --num-faults 3 --first-delay 100 --tick-start 641522475000 --delay 5000 --num-bits 2 \
    --parallel 4 --outdir-prefix runs/random

4) Run precise campaign:
  python3 campaign_manager.py precise \
    --gem5 ./build/RISCV/gem5.opt \
    --checkpoint-dir checkpoint_after_boot \
    --num-sims 5 \
    --reg-target x10 --bit-index 3 --num-bits 1 --tick-start 641522475000 \
    --parallel 3 --outdir-prefix runs/precise
"""
import argparse
import os
import sys
import subprocess
import time
import json
import uuid
import multiprocessing as mp
import sysconfig
import functools
import re
import difflib
from collections import Counter, defaultdict
import attack_parser_correct as ap


def build_gem5_debug_options(args, include_faulter=True):
    """
    Build gem5 debug CLI options from campaign args.

    - Keeps existing Faulter tracing by default for campaign runs.
    - If --debug is set, also enables Exec,-ExecKernel.
    - If --gem5-debug-flags is set, appends those flags (e.g. TLBVerbose,MMU).
    - If --gem5-debug-file is set, uses that filename.
      Otherwise, when --debug is set, defaults to trace.
    """
    debug_flags = []

    if include_faulter:
        debug_flags.append("Faulter")

    if getattr(args, "debug", False):
        debug_flags.extend(["Exec", "-ExecKernel"])

    extra_flags = getattr(args, "gem5_debug_flags", "")
    if extra_flags:
        debug_flags.append(extra_flags)

    if not debug_flags:
        return []

    extra_gem5_opts = [f"--debug-flags={','.join(debug_flags)}"]

    debug_file = getattr(args, "gem5_debug_file", "")
    if not debug_file and getattr(args, "debug", False):
        debug_file = "trace"

    if debug_file:
        extra_gem5_opts.append(f"--debug-file={debug_file}")

    return extra_gem5_opts


def run_gem5_subprocess(instance_args, instance_id, gem5_bin, script, script_args, outdir_base, timeout, golden_path, extra_gem5_opts=None, diffTrace=False):
    """
    Launches a gem5 subprocess and returns the result code, output, and elapsed time.
    """
    start_time = time.time()


    if timeout == None:
        timeout_val = None
    else :
        timeout_val = 2 * timeout

    print(f"[campaign] Starting instance {instance_id}")

    if extra_gem5_opts is None:
        extra_gem5_opts = []

    outdir = os.path.join(outdir_base, f"instance_{instance_id}")
    os.makedirs(outdir, exist_ok=True)

    log_file_path = os.path.join(outdir, "gem5_output.log")

    instance_cmd_args = []
    for key, value in instance_args.items():
        # argparse store_true flags must be passed as presence-only.
        # Also skip None values entirely.
        if value is None:
            continue
        if isinstance(value, bool):
            if value:
                instance_cmd_args.append(f"--{key.replace('_', '-')}")
            continue

        instance_cmd_args.append(f"--{key.replace('_', '-')}")
        instance_cmd_args.append(str(value))

    cmd = [gem5_bin] + ["--outdir", outdir] + extra_gem5_opts + [script] + script_args + instance_cmd_args
    print(f"[manager] Running: {' '.join(cmd)}")

    # Prepare environment with LD_LIBRARY_PATH for Python shared libraries
    env = os.environ.copy()
    libdir = sysconfig.get_config_var('LIBDIR')
    if libdir:
        env['LD_LIBRARY_PATH'] = f"{libdir}:{env.get('LD_LIBRARY_PATH', '')}"

    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout_val,
            env=env
        )
        end_time = time.time()
        elapsed_time = end_time - start_time

        # Save the combined stdout and stderr to the log file
        with open(log_file_path, "w") as f:
            f.write("--- STDOUT ---\n")
            f.write(result.stdout)
            f.write("\n--- STDERR ---\n")
            f.write(result.stderr)

        if result.returncode == 0:
            outcome, info = ap.parserAttack(outdir)
            print(f"Instance {instance_id} finished. Result: {outcome}")
            if diffTrace:
                print("Running diff generator")
                genDiff(outdir, golden_path)
            if info.get("outcome_description"):
                print(f"  Details: {info['outcome_description']}")
            return (outcome, info), elapsed_time, result.stdout
        else:
            print(f"Instance {instance_id} failed with code {result.returncode} error: {result.stderr}")
            return ("CRASH", {"error": "Subprocess failed", "returncode": result.returncode, "stderr": result.stderr}), elapsed_time, result.stderr

    except subprocess.TimeoutExpired:
        end_time = time.time()
        elapsed_time = end_time - start_time
        print(f"Instance {instance_id} timed out after {timeout_val} seconds")
        with open(log_file_path, "w") as f:
            f.write(f"Simulation timed out after {timeout_val} seconds.")
        return ("TIMEOUT", {"error": "Simulation timed out", "timeout_seconds": timeout_val}), elapsed_time, ""
    except FileNotFoundError:
        end_time = time.time()
        elapsed_time = end_time - start_time
        raise Exception("gem5 executable not found")


def make_run_outdir(prefix):
    runid = uuid.uuid4().hex[:8]
    return os.path.join(prefix, runid)


def split_timestamp(line):
    """
    Returns (timestamp, rest_of_line)
    """
    TIMESTAMP_RE = re.compile(r'^(\d+:\s*)')

    m = TIMESTAMP_RE.match(line)
    if m:
        return m.group(1), line[m.end():]
    return "", line

def genDiff(run_trace_dir, golden_dir):
    """
    Generate diff file between run trace and golden trace,
    ignoring timestamps for comparison but preserving them in output.

    The run trace is deleted afterward to save space.
    Golden trace is never modified.

    Expected layout:
      golden_dir/instance_0/trace
      run_trace_dir/trace
    """

    golden_trace = os.path.join(golden_dir, "instance_0", "trace")
    run_trace = os.path.join(run_trace_dir, "trace")
    diff_path = os.path.join(run_trace_dir, "trace.diff")

    if not os.path.isfile(golden_trace):
        raise FileNotFoundError(f"Golden trace not found: {golden_trace}")

    if not os.path.isfile(run_trace):
        raise FileNotFoundError(f"Run trace not found: {run_trace}")

    # Read traces
    with open(golden_trace, "r", encoding="utf-8") as f:
        golden_raw = f.readlines()

    with open(run_trace, "r", encoding="utf-8") as f:
        run_raw = f.readlines()

    # Split timestamps from content
    golden_ts, golden_body = zip(*(split_timestamp(l) for l in golden_raw)) if golden_raw else ([], [])
    run_ts, run_body = zip(*(split_timestamp(l) for l in run_raw)) if run_raw else ([], [])

    matcher = difflib.SequenceMatcher(None, golden_body, run_body)

    diff_lines = []
    diff_lines.append(f"--- GOLDEN:{golden_trace}")
    diff_lines.append(f"+++ RUN:{run_trace}")

    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue

        diff_lines.append(
            f"@@ -{i1 + 1},{i2 - i1} +{j1 + 1},{j2 - j1} @@"
        )

        if tag in ("replace", "delete"):
            for i in range(i1, i2):
                diff_lines.append(f"-{golden_ts[i]}{golden_body[i]}")

        if tag in ("replace", "insert"):
            for j in range(j1, j2):
                diff_lines.append(f"+{run_ts[j]}{run_body[j]}")

    # Write diff (only if differences exist)
    if len(diff_lines) > 2:
        with open(diff_path, "w", encoding="utf-8") as out:
            out.write("\n".join(diff_lines))
    else:
        #TODO still need this ?
        with open(diff_path, "w", encoding="utf-8") as out:
            out.write("# No instruction differences (timestamps ignored)\n")

    # Delete the run trace to save space
    os.remove(run_trace)


def run_random_campaign(args, gem5_bin, golden_time_seconds, golden_path, diffTrace):
    """
    Orchestrates the parallel execution of gem5 simulations, collecting results including duration.
    """
    tasks = []
    base_seed = args.seed if args.seed != 0 else int(time.time())
    mem_range_start_raw = getattr(args, "mem_addr_start", None)
    mem_range_end_raw = getattr(args, "mem_addr_end", None)
    use_memory_fault = mem_range_start_raw is not None or mem_range_end_raw is not None

    if use_memory_fault:
        if not mem_range_start_raw or not mem_range_end_raw:
            print("Error: both --mem-addr-start and --mem-addr-end are required for random memory faults.")
            sys.exit(1)
        try:
            mem_addr_start = int(mem_range_start_raw, 0)
            mem_addr_end = int(mem_range_end_raw, 0)
        except ValueError as exc:
            print(f"Error: invalid memory range value ({exc})")
            sys.exit(1)
        if mem_addr_end <= mem_addr_start:
            print("Error: --mem-addr-end must be greater than --mem-addr-start for memory faults.")
            sys.exit(1)
    else:
        mem_addr_start = None
        mem_addr_end = None

    for i in range(args.num_sims):
        fault_args = {
            "mode": 0,
            "num-faults": args.num_faults,
            "first-delay": args.first_delay,
            "tick-start": args.tick_start,
            "delay": args.delay,
            "num-bits": args.num_bits,
            "seed": base_seed + i,
        }

        if use_memory_fault:
            fault_args.update({
                "fault-type": "memory",
                "mem-addr-start": hex(mem_addr_start),
                "mem-addr-end": hex(mem_addr_end),
                "mem-size": args.mem_size,
            })
            if args.bit_index != 0:
                fault_args["bit-index"] = args.bit_index
            if args.num_bits != 0:
                fault_args["num-bits"] = args.num_bits
        else:
            fault_args["fault-type"] = "register"
            if args.reg_target:
                fault_args["reg-target"] = args.reg_target
            if args.bit_index != 0:
                fault_args["bit-index"] = args.bit_index

        norm_fault_args = {k.replace('-', '_'): v for k, v in fault_args.items()}
        tasks.append((norm_fault_args, i))

    script_dir = os.path.dirname(os.path.abspath(__file__))
    script = os.path.join(script_dir, "restore_and_run.py")

    # build the list of required script arguments
    script_args = [
        "--checkpoint-dir", args.checkpoint_dir,
        "--opensbi", args.opensbi,
        "--disk", args.disk,
        "--kernel", args.kernel,
        "--cpu", args.cpu,
    ]

    # Add optional arguments
    if hasattr(args, 'outdir'):
        script_args.extend(["--outdir", args.outdir])

    extra_gem5_opts = build_gem5_debug_options(args, include_faulter=True)
    if args.debug and not args.gem5_debug_file:
        print("Warning: --debug on random campaigns can generate very large logs.")


    # The static arguments for functools.partial
    partial_run_gem5 = functools.partial(
        run_gem5_subprocess,
        gem5_bin=gem5_bin,
        script=script,
        script_args=script_args,
        outdir_base=args.outdir_prefix,
        timeout=golden_time_seconds,
        extra_gem5_opts=extra_gem5_opts,
        golden_path=golden_path,
        diffTrace=diffTrace,
    )

    # Use a regular list to store the processed results
    processed_results = []

    # Use pool.starmap to run the campaign in parallel
    with mp.Pool(processes=args.parallel) as pool:
        # The result here is a list of tuples: [(code, elapsed, out), ...]
        raw_results = pool.starmap(partial_run_gem5, tasks)

    # Process the raw results to build a structured output
    for i, result_tuple in enumerate(raw_results):
        code, elapsed, out = result_tuple
        processed_results.append({
            "instance_id": i,
            "status": code,
            "elapsed_time_seconds": elapsed,
            "output_log": out,
            "fault_args": tasks[i][0]  # Store the arguments used for this specific run
        })

    return processed_results


def prepare_boot(args,gem5_bin):
    # resolve boot_and_ckpt.py path relative to this campaign manager
    script_dir = os.path.dirname(os.path.abspath(__file__))
    script = os.path.join(script_dir, "boot_and_ckpt.py")

    # script_args for boot_and_ckpt.py
    script_args = [
        "--opensbi", args.opensbi,
        "--disk", args.disk,
        "--kernel", args.kernel,
        "--checkpoint-dir", args.checkpoint_dir,
    ]

    instance_args = {}  # No dynamic args for this run
    instance_id = 0 #single run id
    outdir_base = args.outdir
    timeout = None
    extra_gem5_opts = None

    # Call run_gem5_subprocess
    code, elapsed, out = run_gem5_subprocess(
        instance_args, 
        instance_id, 
        gem5_bin, 
        script, 
        script_args, 
        outdir_base, 
        timeout, 
        extra_gem5_opts= extra_gem5_opts,
        golden_path="",
        diffTrace=False
    )

    # Handle tuple return from parserAttack
    outcome = code[0] if isinstance(code, tuple) else code
    print(f"[prepare] code={outcome} elapsed={elapsed:.1f}s")
    return code, elapsed, out


def golden_run(args, gem5_bin):
    script_dir = os.path.dirname(os.path.abspath(__file__))
    script = os.path.join(script_dir, "restore_and_run.py")

    # Debug trace output
    debugFile = os.path.join(args.outdir, "trace") #TODO fix for others ( not needed)

    cpu="TIMING"

    # gem5 binary options (must come before script path)
    extra_gem5_opts = build_gem5_debug_options(args, include_faulter=True)

    # script args (config script parameters)
    script_args = [
        "--checkpoint-dir", args.checkpoint_dir,
        "--opensbi", args.opensbi,
        "--disk", args.disk,
        "--kernel", args.kernel,
        "--cpu", cpu,
        "--no-fault",  # Explicitly disable fault injection for golden run
    ]

    # Run gem5 subprocess with binary opts placed correctly
    # The new run_gem5_subprocess requires these arguments
    instance_args = {}  # No dynamic args for this run
    instance_id = 0  # We can use a single ID since it's a single run
    outdir_base = args.outdir
    timeout = None # No timeout for golden run to ensure it completes

    # The call to the updated run_gem5_subprocess
    code, elapsed, out = run_gem5_subprocess(
        instance_args,
        instance_id,
        gem5_bin,
        script,
        script_args,
        outdir_base,
        timeout,
        extra_gem5_opts=extra_gem5_opts,
        golden_path="",
        diffTrace=False
    )#Make sure to run with no diff
    # Process the results
    print(f"[golden] code={code} elapsed={elapsed:.1f}s")
    return code, elapsed, out

def run_precise_campaign(args, gem5_bin, golden_time_seconds, golden_path, diffTrace=False):
    """
    Runs a precise fault injection campaign from a fault list file.
    Supports both register and memory faults from the same file.
    
    Fault file format:
        - Lines without prefix or with 'R' prefix: Register faults
        - Lines with 'M' prefix: Memory faults
    
    Register fault: mode,num_faults,first_delay,tick_start,delay,reg_target,bit_index,num_bits
    Memory fault:   Mmode,num_faults,first_delay,tick_start,delay,mem_address,bit_index,num_bits
    """
    fault_list_path = args.fault_list_file
    if not os.path.exists(fault_list_path):
        print(f"Error: Fault list file not found at {fault_list_path}")
        return []

    # Import the unified parser from attack_parser_correct
    from attack_parser_correct import parse_unified_fault_file
    
    # Parse faults (both register and memory)
    register_faults, memory_faults = parse_unified_fault_file(fault_list_path)
    
    if register_faults is None:
        print("Error parsing fault file")
        return []
    
    # Create tasks for each fault
    tasks = []
    task_id = 0
    
    # Process register faults
    for fault in register_faults:
        fault_args = {
            "mode": 1,  # Precise mode for register faults
            "num_faults": fault['num_faults'],
            "first_delay": fault['first_delay'],
            "tick_start": fault['tick_start'],
            "delay": fault['delay'],
            "reg_target": fault['reg_target'],
            "bit_index": fault['bit_index'],
            "num_bits": fault['num_bits'],
            "fault_type": "register"
        }
        norm_fault_args = {k.replace('-', '_'): v for k, v in fault_args.items()}
        tasks.append((norm_fault_args, task_id))
        task_id += 1
    
    # Process memory faults
    for fault in memory_faults:
        fault_args = {
            "mode": 1,  # Precise mode for memory faults
            "num_faults": fault['num_faults'],
            "first_delay": fault['first_delay'],
            "tick_start": fault['tick_start'],
            "delay": fault['delay'],
            "mem_target": hex(fault['mem_address']),  # Convert to hex for clarity
            "mem_size": fault.get('mem_size', 4),
            "bit_index": fault['bit_index'],
            "num_bits": fault['num_bits'],
            "fault_type": "memory"
        }

        # Per-fault vaddr support (from fault file): if the address token was
        # prefixed with 'v', request vaddr->paddr translation for this fault.
        if fault.get('mem_address_is_vaddr', False):
            fault_args["is_vaddr"] = True
            fault_args["tc_index"] = getattr(args, 'tc_index', 0)

        norm_fault_args = {k.replace('-', '_'): v for k, v in fault_args.items()}
        tasks.append((norm_fault_args, task_id))
        task_id += 1
    
    if not tasks:
        print("No valid tasks found in the fault list file. Exiting.")
        return []
    
    print(f"\n [precise] Parsed {len(register_faults)} register faults and {len(memory_faults)} memory faults \n")

    script_dir = os.path.dirname(os.path.abspath(__file__))
    script = os.path.join(script_dir, "restore_and_run.py")

    if not tasks:
        print("No valid tasks found in the fault list file. Exiting.")
        return []

    script_dir = os.path.dirname(os.path.abspath(__file__))
    script = os.path.join(script_dir, "restore_and_run.py")

    script_args = [
        "--checkpoint-dir", args.checkpoint_dir,
        "--opensbi", args.opensbi,
        "--disk", args.disk,
        "--kernel", args.kernel,
        "--cpu", args.cpu,
    ]

    if hasattr(args, 'outdir'):
        script_args.extend(["--outdir", args.outdir]) #Fixup for output directory

    extra_gem5_opts = build_gem5_debug_options(args, include_faulter=True)

    partial_run_gem5 = functools.partial(
        run_gem5_subprocess,
        gem5_bin=gem5_bin,
        script=script,
        script_args=script_args,
        outdir_base=args.outdir_prefix,
        timeout=golden_time_seconds,
        extra_gem5_opts=extra_gem5_opts,
        golden_path=golden_path,
        diffTrace=diffTrace,
    )

    processed_results = []

    with mp.Pool(processes=args.parallel) as pool:
        raw_results = pool.starmap(partial_run_gem5, tasks)

    for i, result_tuple in enumerate(raw_results):
        code, elapsed, out = result_tuple
        processed_results.append({
            "instance_id": i,
            "status": code,
            "elapsed_time_seconds": elapsed,
            "output_log": out,
            "fault_args": tasks[i][0]
        })

    return processed_results

def extract_campaign_statistics(summary_path, outdir):
    """
    Extract statistics from a campaign_summary.json file and save them into statistics.json.
    """
    # regex for parsing faults for random mode (as in precise I have the file ) but still needed
    FAULT_RE = re.compile(
    r"(\d+): board\.faulter: Injecting fault at tick (\d+): reg=([^ ]+) bit=(\d+) numBits=(\d+)"
    )

    with open(summary_path, "r") as f:
        data = json.load(f)

    outcomes = Counter()
    reg_classes = Counter()
    bit_distribution = defaultdict(Counter)         # {reg_class: {bit_idx: count}}
    reg_target_distribution = defaultdict(Counter)  # {reg_class: {reg_name: count}}
    successful_runs = []

    for run in data:
        status = run.get("status")
        if isinstance(status, list):  # random campaign format, TODO check for precise campaign
            outcome = status[0]
        else:
            outcome = status
        outcomes[outcome] += 1

        run_id = run.get("instance_id", "unknown")
        outlog = run.get("output_log", "")
        fault_args = run.get("fault_args", {})

        executed_faults = []
        for match in FAULT_RE.finditer(outlog):
            full_reg = match.group(3)  # e.g. "integer:integer[5]"
            reg_class = full_reg.split(":")[0] if ":" in full_reg else full_reg
            reg_classes[reg_class] += 1

            bit_idx = int(match.group(4))
            bit_distribution[reg_class][bit_idx] += 1
            reg_target_distribution[reg_class][full_reg] += 1

            executed_faults.append({
                "sim_tick": int(match.group(1)),
                "inject_tick": int(match.group(2)),
                "reg": full_reg,
                "bit": bit_idx,
                "num_bits": int(match.group(5)),
            })

        if outcome in ["SUCCESS", "SILENT_ERROR"]: 
            successful_runs.append({
                "instance_id": run_id,
                "fault_args": fault_args,
                "executed_faults": executed_faults
            })

    total_faults = sum(reg_classes.values())
    reg_percentages = {
        cls: (count / total_faults * 100 if total_faults > 0 else 0)
        for cls, count in reg_classes.items()
    }

    stats = {
        "total_faults": total_faults,
        "outcomes": dict(outcomes),
        "register_class_counts": dict(reg_classes),
        "register_class_percentages": reg_percentages,
        "bit_distribution_per_class": {cls: dict(bits) for cls, bits in bit_distribution.items()},
        "register_targets_per_class": {cls: dict(regs) for cls, regs in reg_target_distribution.items()},
        "successful_runs": successful_runs,
    }

    stats_path = os.path.join(outdir, "statistics.json")
    with open(stats_path, "w") as f:
        json.dump(stats, f, indent=2)

    print(f"[manager] Statistics written to {stats_path}")

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["prepare", "golden", "random", "precise"], help="Mode to run")
    parser.add_argument("--gem5", required=True, help="Path to gem5 binary (e.g. build/RISCV/gem5.opt)")
    parser.add_argument("--opensbi", required=True)
    parser.add_argument("--disk", required=True)
    parser.add_argument("--kernel", required=True)
    parser.add_argument("--checkpoint-dir", default="checkpoint_after_boot")
    parser.add_argument("--outdir", default="m5out_manager")  # for prepare/golden
    parser.add_argument("--outdir-prefix", default="m5out_runs")  # for per-run folders
    parser.add_argument("--cpu", default="TIMING")

    # Precise mode argument
    parser.add_argument("--fault-list-file", type=str, help="Path to the fault list file for precise mode.")
    # campaign options
    parser.add_argument("--num-sims", type=int, default=1)  # Nums of sims to run 
    parser.add_argument("--parallel", type=int, default=1)  # Nums of sims to execute parallel
    parser.add_argument("--num-faults", type=int, default=1)
    parser.add_argument("--first-delay", type=int, default=0)
    parser.add_argument("--tick-start", type=int, default=0)
    parser.add_argument("--delay", type=int, default=0)
    parser.add_argument("--num-bits", type=int, default=1)
    parser.add_argument("--reg-target", type=str, default="")
    parser.add_argument("--bit-index", type=int, default=0)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--mem-target", type=str, default=None, help="Precise memory address for deterministic faults (precise workflows only).")
    parser.add_argument("--mem-addr-start", type=str, default=None, help="Start of the memory address range for random memory faults (hex or decimal).")
    parser.add_argument("--mem-addr-end", type=str, default=None, help="End (exclusive) of the memory address range for random memory faults (hex or decimal).")
    parser.add_argument("--mem-size", type=int, default=4, help="Access size in bytes for memory faults (1,2,4,8,...).")
    parser.add_argument("--debug", action="store_true", help="Enable the --debug-flags=Faulter flag for gem5.")
    # Golden baseline path
    parser.add_argument("--golden-outdir", type=str, help="Path to the golden run folder (must contain baseline.json)")
    parser.add_argument("--diff-trace", action="store_true", help="Used for (random) or (precise) needs --debug, generates diff between golden trace and run trace and saves it in run folder")

    parser.add_argument("--gem5-debug-flags", type=str, default="", help="Comma-separated gem5 debug flags (e.g., TLBVerbose,MMU)")
    parser.add_argument("--gem5-debug-file", type=str, default="", help="gem5 debug output filename (e.g., va2pa.log)")

    args = parser.parse_args()

    if args.mode in ["random", "precise"]: #Need to create the folder only for the multi-run modes
        os.makedirs(args.outdir_prefix, exist_ok=True)

    if args.mode == "prepare":
        code, elapsed, out = prepare_boot(args, args.gem5)
        outcome = code[0] if isinstance(code, tuple) else code
        print(f"Prepare done: {outcome} in {elapsed:.1f}s")
        sys.exit(0 if outcome == "SUCCESS" else 1)

    if args.mode == "golden":
        # Golden run explicitly requested
        code, elapsed, out = golden_run(args, args.gem5)
        outcome = code[0] if isinstance(code, tuple) else code
        if outcome in ["NO_EFFECT", "HANG"]:
            baseline_file = os.path.join(args.outdir, "baseline.json")
            with open(baseline_file, "w") as f:
                json.dump({"rc": code, "elapsed": elapsed}, f, indent=2)
            print(f"[manager] Golden run complete. Baseline written to {baseline_file}")
            sys.exit(0)
        else:
            print("[manager] Golden run failed.")
            sys.exit(1)

    if args.mode in ["random", "precise"]:
        if not args.golden_outdir:
            print("Error: --golden-outdir is required for random and precise modes.")
            sys.exit(1)

        baseline_file = os.path.join(args.golden_outdir, "baseline.json")
        if not os.path.exists(baseline_file):
            print(f"Error: baseline.json not found in {args.golden_outdir}. Run golden first.")
            sys.exit(1)

        try:
            with open(baseline_file, "r") as f:
                baseline = json.load(f)
            golden_time = baseline.get("elapsed", 60)
        except Exception as e:
            print(f"Error reading baseline.json: {e}")
            sys.exit(1)

        if args.mode == "random":
            results = run_random_campaign(args, args.gem5, golden_time, args.golden_outdir, args.diff_trace)
        else:  # precise
            if not args.fault_list_file:
                print("Error: --fault-list-file is required for precise mode.")
                sys.exit(1)
            results = run_precise_campaign(args, args.gem5, golden_time, args.golden_outdir, args.diff_trace)

        # write campaign summary
        summary_path = os.path.join(args.outdir_prefix, "campaign_summary.json")
        with open(summary_path, "w") as f:
            json.dump(results, f, indent=2)
        print(f"[manager] Campaign finished. Summary written to {summary_path}")

        # Stats generation
        extract_campaign_statistics(summary_path, args.outdir_prefix)

if __name__ == "__main__":
    main()


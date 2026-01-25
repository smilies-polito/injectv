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
import functools
import re
import difflib
from collections import Counter, defaultdict
import attack_parser as ap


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
        instance_cmd_args.append(f"--{key.replace('_', '-')}")
        instance_cmd_args.append(str(value))

    cmd = [gem5_bin] + ["--outdir", outdir] + extra_gem5_opts + [script] + script_args + instance_cmd_args
    print(f"[manager] Running: {' '.join(cmd)}")

    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout_val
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
            res = ap.parserAttack(outdir)
            print(f"Instance {instance_id} finished. Result code: {res}")
            if diffTrace:
                print("Running diff generator")
                genDiff(outdir,golden_path)
            return res, elapsed_time, result.stdout
        else:
            print(f"Instance {instance_id} failed with code {result.returncode} error: {result.stderr}")
            return "CRASH", elapsed_time, result.stderr

    except subprocess.TimeoutExpired:
        end_time = time.time()
        elapsed_time = end_time - start_time
        print(f"Instance {instance_id} timed out after {timeout_val} seconds")
        with open(log_file_path, "w") as f:
            f.write(f"Simulation timed out after {timeout_val} seconds.")
        return "TIMEOUT", elapsed_time, ""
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

    extra_gem5_opts = ["--debug-flags=Faulter"]
    if args.debug:
        print("DO NOT USE DEBUG with random it will generate huge amount of logs: disabled be default") #TODO refactor warning
        extra_gem5_opts = [
            f"--debug-flags=Exec,-ExecKernel,Faulter",
            f"--debug-file=trace",
        ]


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

    print(f"[prepare] code={code} elapsed={elapsed:.1f}s")
    return code, elapsed, out


def golden_run(args, gem5_bin):
    script_dir = os.path.dirname(os.path.abspath(__file__))
    script = os.path.join(script_dir, "restore_and_run.py")

    # Debug trace output
    debugFile = os.path.join(args.outdir, "trace") #TODO fix for others ( not needed)

    cpu="ATOMIC"

    # gem5 binary options (must come before script path)
    extra_gem5_opts = []
    if args.debug :
        extra_gem5_opts = [
            f"--debug-flags=Exec,-ExecKernel,Faulter",
            f"--debug-file=trace",
        ]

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
    """
    fault_list_path = args.fault_list_file
    if not os.path.exists(fault_list_path):
        print(f"Error: Fault list file not found at {fault_list_path}")
        return []

    tasks = []

    # Read and parse the fault list file
    with open(fault_list_path, 'r') as f:
        lines = f.readlines()

    for i, line in enumerate(lines):
        line = line.strip()
        if not line or line.startswith('#'):
            continue  # Skip empty lines and comments

        try:
            # Split the line by comma and convert to appropriate types
            parts = line.split(',')
            if len(parts) != 7:
                raise ValueError("Incorrect number of parameters")

            num_faults = int(parts[0])
            first_delay = int(parts[1])
            tick_start = int(parts[2])
            delay = int(parts[3])
            reg_target = parts[4].strip()
            bit_index = int(parts[5])
            num_bits = int(parts[6])

            # Prepare the fault arguments for this specific run
            fault_args = {
                "num-faults": num_faults,
                "first-delay": first_delay,
                "tick-start": tick_start,
                "delay": delay,
                "reg-target": reg_target,
                "bit-index": bit_index,
                "num-bits": num_bits,
                "mode": 1 # Mode 1 for precise fault injection
            }
            norm_fault_args = {k.replace('-', '_'): v for k, v in fault_args.items()}
            tasks.append((norm_fault_args, i))

        except (ValueError, IndexError) as e:
            print(f"Error parsing line {i+1} in fault list file: {line.strip()}. Error: {e}")
            continue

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

    extra_gem5_opts = ["--debug-flags=Faulter"]
    if args.debug:
        extra_gem5_opts.append("--debug-flags=Exec,-ExecKernel")
        extra_gem5_opts.append("--debug-file=trace")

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

        if outcome == "SUCCESS":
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
    parser.add_argument("--debug", action="store_true", help="Enable the --debug-flags=Faulter flag for gem5.")
    # Golden baseline path
    parser.add_argument("--golden-outdir", type=str, help="Path to the golden run folder (must contain baseline.json)")
    parser.add_argument("--diff-trace", action="store_true", help="Used for (random) or (precise) needs --debug, generates diff between golden trace and run trace and saves it in run folder")

    args = parser.parse_args()

    if args.mode in ["random", "precise"]: #Need to create the folder only for the multi-run modes
        os.makedirs(args.outdir_prefix, exist_ok=True)

    if args.mode == "prepare":
        code, elapsed, out = prepare_boot(args, args.gem5)
        print(f"Prepare done: {code} in {elapsed:.1f}s")
        sys.exit(0 if code == "SUCCESS" else 1)

    if args.mode == "golden":
        # Golden run explicitly requested
        code, elapsed, out = golden_run(args, args.gem5)
        if "NO_EFFECT" in code:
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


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
import shutil
import subprocess
import time
import json
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed

import attack_parser as ap

def run_gem5_subprocess(gem5_bin, script, script_args, outdir, timeout=None, quiet=False, extra_gem5_opts=None):
    """
    Launch gem5 subprocess for the given script and args.

    Important: put --outdir BEFORE the script so the gem5 binary itself uses the outdir.
    Returns (returncode, elapsed_seconds, message).

    - gem5_bin: path to gem5 binary
    - script: absolute path to the python script to run under gem5
    - script_args: list of args for the python script (do NOT include --outdir here)
    - outdir: desired gem5 output folder (will be created/cleaned)
    - timeout: seconds or None
    - quiet: if True, do NOT stream console output to terminal (log only)
    """
    if extra_gem5_opts is None:
        extra_gem5_opts = []
    # Canonicalize outdir path
    outdir = os.path.abspath(outdir)

    # Remove any --outdir tokens from script_args (handle both "--outdir X" and "--outdir=X")
    filtered_script_args = []
    skip_next = False
    for a in script_args:
        if skip_next:
            skip_next = False
            continue
        if a == "--outdir":
            skip_next = True
            continue
        if a.startswith("--outdir="):
            continue
        filtered_script_args.append(a)

    # Build the command so the gem5 binary receives --outdir before the script
    cmd = [gem5_bin] + ["--outdir", outdir] + extra_gem5_opts + [script] + script_args 
    env = os.environ.copy()

    # Ensure outdir exists and is empty (gem5 will also populate it)
    if os.path.exists(outdir):
        shutil.rmtree(outdir)
    os.makedirs(outdir, exist_ok=True)

    print(f"[manager] Running: {' '.join(cmd)} (outdir={outdir})")
    start = time.time()
    log_path = os.path.join(outdir, "gem5_run_output.txt")

    try:
        with open(log_path, "w") as logfile:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                env=env,
                text=True,
                bufsize=1,
            )

            # Stream to terminal unless quiet is True
            if not quiet:
                for line in iter(proc.stdout.readline, ''):
                    print(line, end="")      # live terminal
                    logfile.write(line)
                    logfile.flush()
            else:
                # Still consume the stream and write to logfile to avoid blocking
                for line in iter(proc.stdout.readline, ''):
                    logfile.write(line)
                    logfile.flush()

            proc.wait(timeout=timeout)
            elapsed = time.time() - start
            return proc.returncode, elapsed, f"Output saved in {log_path}"

    except subprocess.TimeoutExpired:
        elapsed = time.time() - start
        proc.kill()
        return -1, elapsed, "TIMEOUT"

    except Exception as e:
        elapsed = time.time() - start
        with open(log_path, "a") as logfile:
            logfile.write(f"ERROR launching gem5: {e}\n")
        return -2, elapsed, str(e)

def prepare_boot(gem5_bin, opensbi, disk, kernel, checkpoint_dir, outdir):
    # resolve boot_and_ckpt.py path relative to this campaign manager
    script_dir = os.path.dirname(os.path.abspath(__file__))
    script = os.path.join(script_dir, "boot_and_ckpt.py")
    args = [
        "--opensbi", opensbi,
        "--disk", disk,   # match argparse name in boot_and_ckpt.py
        "--kernel", kernel,
        "--checkpoint-dir", checkpoint_dir,
    ]
    code, elapsed, out = run_gem5_subprocess(
        gem5_bin, script, args, outdir, timeout=None  # No timeout for full boot
    )
    print(f"[prepare] code={code} elapsed={elapsed:.1f}s")
    return code == 0

def golden_run(gem5_bin, checkpoint_dir, opensbi, disk, kernel, outdir, cpu="TIMING"):
    script_dir = os.path.dirname(os.path.abspath(__file__))
    script = os.path.join(script_dir, "restore_and_run.py")

    # Debug trace output
    #debugFile = os.path.join(outdir, "trace")
    debugFile = "trace"

    # gem5 binary options (must come before script path)
    gem5_opts = [
        f"--debug-flags=ExecAll,Faulter",
        f"--debug-file={debugFile}",
    ]

    # script args (config script parameters)
    script_args = [
        "--checkpoint-dir", checkpoint_dir,
        "--opensbi", opensbi,
        "--disk", disk,
        "--kernel", kernel,
        "--cpu", cpu,
        "--no-fault",
    ]

    # Run gem5 subprocess with binary opts placed correctly
    code, elapsed, out = run_gem5_subprocess(
        gem5_bin, script, script_args, outdir, timeout=None, extra_gem5_opts=gem5_opts
    )
    print(f"[golden] code={code} elapsed={elapsed:.1f}s")
    return code, elapsed, out


def single_fault_run(gem5_bin, checkpoint_dir, opensbi, disk, kernel, outdir,
                     cpu, fault_args, timeout=None):
    """
    Launch a single run that restores checkpoint and attaches FaultInjector per fault_args dict.
    fault_args keys must match CLI of restore_and_run.py (num-faults, first-delay, tick-start...)
    """
    script_dir = os.path.dirname(os.path.abspath(__file__))
    script = os.path.join(script_dir, "restore_and_run.py")
    args = ["--checkpoint-dir", checkpoint_dir, "--opensbi", opensbi, "--disk", disk, "--kernel", kernel, "--cpu", cpu]
    # append fault args
    for k, v in fault_args.items():
        if v is None:
            continue
        key = f"--{k.replace('_','-')}"
        args.append(key)
        if isinstance(v, bool):
            if v: args.append("1")
        else:
            args.append(str(v))
    code, elapsed, out = run_gem5_subprocess(gem5_bin, script, args, outdir, timeout=timeout, quiet=True)
    return code, elapsed, out

def make_run_outdir(prefix):
    runid = uuid.uuid4().hex[:8]
    return os.path.join(prefix, runid)

def run_random_campaign(args, gem5_bin, golden_time_seconds):
    results = []
    parallel = args.parallel
    print(f"[manager] Starting random campaign with {args.num_sims} sims, parallel={parallel}, timeout={golden_time_seconds:.1f}s")

    with ThreadPoolExecutor(max_workers=parallel) as ex:
        futures = {}
        for i in range(args.num_sims):
            outdir = make_run_outdir(args.outdir_prefix)
            fault_args = {
                "mode": 0,
                "num-faults": args.num_faults,
                "first-delay": args.first_delay,
                "tick-start": args.tick_start,
                "delay": args.delay,
                "num-bits": args.num_bits,
                "seed": args.seed if args.seed != 0 else int(time.time()) + i,
            }
            norm_fault_args = {k.replace('-', '_'): v for k, v in fault_args.items()}
            timeout = 2 * golden_time_seconds

            print(f"[manager] Launching run {outdir} with seed={norm_fault_args['seed']}, timeout={timeout}")

            fut = ex.submit(
                single_fault_run,
                gem5_bin, args.checkpoint_dir, args.opensbi, args.disk, args.kernel,
                outdir, args.cpu, norm_fault_args, timeout
            )
            futures[fut] = (outdir, norm_fault_args)

        for fut in as_completed(futures):
            outdir, fault_args = futures[fut]
            code, elapsed, out = fut.result()
            outcome, info = ap.parserAttack(outdir)

            if code == -1:
                outcome = "HANG"
            elif code < 0:
                outcome = "CRASH"

            results.append({
                "outdir": outdir,
                "fault_args": fault_args,
                "rc": code,
                "elapsed": elapsed,
                "outcome": outcome,
                "info": info
            })
            print(f"[campaign] finished {outdir} -> {outcome} rc={code} elapsed={elapsed:.1f}s")

    return results
def run_precise_campaign(args, gem5_bin, golden_time_seconds):
    # similar to random but with provided reg target / bit-index etc.
    tasks = []
    results = []
    parallel = args.parallel
    with ThreadPoolExecutor(max_workers=parallel) as ex:
        futures = []
        for i in range(args.num_sims):
            outdir = make_run_outdir(args.outdir_prefix)
            seed_val = args.seed if args.seed != 0 else int(time.time()) + i
            fault_args = {
                "mode": 1,
                "num-faults": args.num_faults,
                "tick-start": args.tick_start,
                "delay": args.delay,
                "reg-target": args.reg_target,
                "bit-index": args.bit_index,
                "num-bits": args.num_bits,
                "seed": seed_val, #TODO remove
            }
            norm_fault_args = {k.replace('-', '_'): v for k, v in fault_args.items()}
            timeout = max(10, 2 * golden_time_seconds)
            futures.append(ex.submit(single_fault_run, gem5_bin, args.checkpoint_dir, args.opensbi, args.disk, args.kernel, outdir, args.cpu, norm_fault_args, timeout))
            tasks.append((outdir, norm_fault_args))
        for fut, meta in zip(futures, tasks):
            outdir, fault_args = meta
            code, elapsed, out = fut.result()
            outcome, info = ap.parserAttack(outdir)
            if code == -1:
                outcome = "HANG"
            elif code < 0:
                outcome = "CRASH"
            results.append({"outdir": outdir, "fault_args": fault_args, "rc": code, "elapsed": elapsed, "outcome": outcome, "info": info})
            print(f"[campaign] run {outdir} -> {outcome} rc={code} elapsed={elapsed:.1f}s")
    return results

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
    # campaign options
    parser.add_argument("--num-sims", type=int, default=1) # Nums of sims to run 
    parser.add_argument("--parallel", type=int, default=1) # Nums of sims to execute parallel
    parser.add_argument("--num-faults", type=int, default=1)
    parser.add_argument("--first-delay", type=int, default=0)
    parser.add_argument("--tick-start", type=int, default=0)
    parser.add_argument("--delay", type=int, default=0)
    parser.add_argument("--num-bits", type=int, default=1)
    parser.add_argument("--reg-target", type=str, default="")
    parser.add_argument("--bit-index", type=int, default=0)
    parser.add_argument("--seed", type=int, default=0)
    args = parser.parse_args()

    os.makedirs(args.outdir_prefix, exist_ok=True)

    if args.mode == "prepare":
        ok = prepare_boot(args.gem5, args.opensbi, args.disk, args.kernel, args.checkpoint_dir, args.outdir)
        print("Prepare done:", ok)
        return

    if args.mode == "golden":
        code, elapsed, out = golden_run(args.gem5, args.checkpoint_dir, args.opensbi, args.disk, args.kernel, args.outdir, args.cpu)
        print(f"Golden run rc={code} time={elapsed:.1f}s")
        # write baseline info
        baseline = {"rc": code, "elapsed": elapsed}
        with open(os.path.join(args.outdir, "baseline.json"), "w") as f:
            json.dump(baseline, f, indent=2)
        return

    # For campaigns we need a baseline timing to detect hangs (2x baseline)
    # Attempt to load baseline from golden_run/stats.txt and text extract it : 
    baseline_file = os.path.join(args.outdir, "baseline.json")  
    golden_time = 60
    if os.path.exists(baseline_file):
        try:
            with open(baseline_file, "r") as f:
                baseline = json.load(f)
            golden_time = baseline.get("elapsed", golden_time)
        except Exception:
            pass
    else:
        print("[manager] Baseline not found; running a golden run to measure baseline.")
        code, elapsed, out = golden_run(args.gem5, args.checkpoint_dir, args.opensbi, args.disk, args.kernel, args.outdir, args.cpu)
        golden_time = elapsed
        with open(os.path.join(args.outdir, "baseline.json"), "w") as f:
            json.dump({"rc": code, "elapsed": elapsed}, f, indent=2)

    if args.mode == "random":
        results = run_random_campaign(args, args.gem5, golden_time)
    elif args.mode == "precise":
        results = run_precise_campaign(args, args.gem5, golden_time)
    else:
        print("Unknown mode")
        return

    # write campaign summary
    summary_path = os.path.join(args.outdir_prefix, "campaign_summary.json")
    with open(summary_path, "w") as f:
        json.dump(results, f, indent=2)
    print(f"[manager] Campaign finished. Summary written to {summary_path}")

if __name__ == "__main__":
    main()


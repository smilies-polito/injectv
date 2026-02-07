#!/bin/bash

# Exit on any individual command failure
set -e

echo "-------------------------------------------------------"
echo "Starting Simulation Campaign: v1 - Initial Runs"
echo "Started at: $(date)"
echo "-------------------------------------------------------"

echo "Section v0 byteArrayCompare"

#python3 runner/campaign_manager.py random --gem5 ./gem5/build/RISCV/gem5.opt --opensbi ./image/fw_jump.elf --disk ./paper_runs/images/riscv_disk_pin_0 --kernel ./image/vmlinux --checkpoint-dir ./paper_runs/runs_very0/boot_checkpoint --golden-outdir ./paper_runs/runs_very0/m5out_golden_trace --num-sims 400 --parallel 6 --num-faults 6 --first-delay 0 --tick-start 2605462079000 --delay 50000 --num-bits 2 --mem-addr-start 0x80000000 --mem-addr-end 0x80010000 --outdir-prefix ./paper_runs/runs_very0/mem_random_byte_6 --debug --diff-trace --cpu TIMING

#python3 runner/campaign_manager.py random --gem5 ./gem5/build/RISCV/gem5.opt --opensbi ./image/fw_jump.elf --disk ./paper_runs/images/riscv_disk_pin_0 --kernel ./image/vmlinux --checkpoint-dir ./paper_runs/runs_very0/boot_checkpoint --golden-outdir ./paper_runs/runs_very0/m5out_golden_trace --num-sims 400 --parallel 6 --num-faults 6 --first-delay 0 --tick-start 2605462079000 --delay 50000 --num-bits 2 --outdir-prefix ./paper_runs/runs_very0/reg_random_byte_6 --debug --diff-trace --cpu TIMING

echo "Section v0 verifyPIN"

#python3 runner/campaign_manager.py random --gem5 ./gem5/build/RISCV/gem5.opt --opensbi ./image/fw_jump.elf --disk ./paper_runs/images/riscv_disk_pin_0 --kernel ./image/vmlinux --checkpoint-dir ./paper_runs/runs_very0/boot_checkpoint --golden-outdir ./paper_runs/runs_very0/m5out_golden_trace --num-sims 400 --parallel 6 --num-faults 6 --first-delay 0 --tick-start 2605462111000 --delay 50000 --num-bits 2 --mem-addr-start 0x80000000 --mem-addr-end 0x80010000 --outdir-prefix ./paper_runs/runs_very0/mem_random_verify_6 --debug --diff-trace --cpu TIMING

#python3 runner/campaign_manager.py random --gem5 ./gem5/build/RISCV/gem5.opt --opensbi ./image/fw_jump.elf --disk ./paper_runs/images/riscv_disk_pin_0 --kernel ./image/vmlinux --checkpoint-dir ./paper_runs/runs_very0/boot_checkpoint --golden-outdir ./paper_runs/runs_very0/m5out_golden_trace --num-sims 400 --parallel 6 --num-faults 6 --first-delay 0 --tick-start 2605462111000 --delay 50000 --num-bits 2 --outdir-prefix ./paper_runs/runs_very0/reg_random_verify_6 --debug --diff-trace --cpu TIMING


echo "section v1 byteArrayCompare"

#python3 runner/campaign_manager.py random --gem5 ./gem5/build/RISCV/gem5.opt --opensbi ./image/fw_jump.elf --disk ./paper_runs/images/riscv_disk_pin_1 --kernel ./image/vmlinux --checkpoint-dir ./paper_runs/runs_very1/boot_checkpoint --golden-outdir ./paper_runs/runs_very1/m5out_golden_trace --num-sims 400 --parallel 6 --num-faults 6 --first-delay 0 --tick-start 2605458306000 --delay 50000 --num-bits 2 --mem-addr-start 0x80000000 --mem-addr-end 0x80010000 --outdir-prefix ./paper_runs/runs_very1/mem_random_byte_6 --debug --diff-trace --cpu TIMING

#python3 runner/campaign_manager.py random --gem5 ./gem5/build/RISCV/gem5.opt --opensbi ./image/fw_jump.elf --disk ./paper_runs/images/riscv_disk_pin_1 --kernel ./image/vmlinux --checkpoint-dir ./paper_runs/runs_very1/boot_checkpoint --golden-outdir ./paper_runs/runs_very1/m5out_golden_trace --num-sims 400 --parallel 6 --num-faults 6 --first-delay 0 --tick-start 2605458306000 --delay 50000 --num-bits 2 --outdir-prefix ./paper_runs/runs_very1/reg_random_byte_6 --debug --diff-trace --cpu TIMING



echo "section v1: verifyPIN()"


#python3 runner/campaign_manager.py random --gem5 ./gem5/build/RISCV/gem5.opt --opensbi ./image/fw_jump.elf --disk ./paper_runs/images/riscv_disk_pin_1 --kernel ./image/vmlinux --checkpoint-dir ./paper_runs/runs_very1/boot_checkpoint --golden-outdir ./paper_runs/runs_very1/m5out_golden_trace --num-sims 400 --parallel 6 --num-faults 6 --first-delay 0 --tick-start 2605458420000 --delay 50000 --num-bits 2 --mem-addr-start 0x80000000 --mem-addr-end 0x80010000 --outdir-prefix ./paper_runs/runs_very1/mem_random_verify_6 --debug --diff-trace --cpu TIMING

#python3 runner/campaign_manager.py random --gem5 ./gem5/build/RISCV/gem5.opt --opensbi ./image/fw_jump.elf --disk ./paper_runs/images/riscv_disk_pin_1 --kernel ./image/vmlinux --checkpoint-dir ./paper_runs/runs_very1/boot_checkpoint --golden-outdir ./paper_runs/runs_very1/m5out_golden_trace --num-sims 400 --parallel 6 --num-faults 6 --first-delay 0 --tick-start 2605458420000 --delay 50000 --num-bits 2 --outdir-prefix ./paper_runs/runs_very1/reg_random_verify_6 --debug --diff-trace --cpu TIMING

echo "-------------------------------------------------------"
echo "Section: v2 - byteArrayCompare X"
echo "-------------------------------------------------------"

#python3 runner/campaign_manager.py random --gem5 ./gem5/build/RISCV/gem5.opt --opensbi ./image/fw_jump.elf --disk ./paper_runs/images/riscv_disk_pin_2 --kernel ./image/vmlinux --checkpoint-dir ./paper_runs/runs_very2/boot_checkpoint --golden-outdir ./paper_runs/runs_very2/m5out_golden_trace --num-sims 400 --parallel 6 --num-faults 6 --first-delay 0 --tick-start 2605454282000 --delay 50000 --num-bits 2 --mem-addr-start 0x80000000 --mem-addr-end 0x80010000 --outdir-prefix ./paper_runs/runs_very2/mem_random_byte_6 --debug --diff-trace --cpu TIMING

#python3 runner/campaign_manager.py random --gem5 ./gem5/build/RISCV/gem5.opt --opensbi ./image/fw_jump.elf --disk ./paper_runs/images/riscv_disk_pin_2 --kernel ./image/vmlinux --checkpoint-dir ./paper_runs/runs_very2/boot_checkpoint --golden-outdir ./paper_runs/runs_very2/m5out_golden_trace --num-sims 400 --parallel 6 --num-faults 6 --first-delay 0 --tick-start 2605454282000 --delay 50000 --num-bits 2 --outdir-prefix ./paper_runs/runs_very2/reg_random_byte_6 --debug --diff-trace --cpu TIMING

echo "-------------------------------------------------------"
echo "Section: v2 - verifyPIN"
echo "-------------------------------------------------------"

#python3 runner/campaign_manager.py random --gem5 ./gem5/build/RISCV/gem5.opt --opensbi ./image/fw_jump.elf --disk ./paper_runs/images/riscv_disk_pin_2 --kernel ./image/vmlinux --checkpoint-dir ./paper_runs/runs_very2/boot_checkpoint --golden-outdir ./paper_runs/runs_very2/m5out_golden_trace --num-sims 400 --parallel 6 --num-faults 6 --first-delay 0 --tick-start 2605454415000 --delay 50000 --num-bits 2 --mem-addr-start 0x80000000 --mem-addr-end 0x80010000 --outdir-prefix ./paper_runs/runs_very2/mem_random_verify_6 --debug --diff-trace --cpu TIMING

#python3 runner/campaign_manager.py random --gem5 ./gem5/build/RISCV/gem5.opt --opensbi ./image/fw_jump.elf --disk ./paper_runs/images/riscv_disk_pin_2 --kernel ./image/vmlinux --checkpoint-dir ./paper_runs/runs_very2/boot_checkpoint --golden-outdir ./paper_runs/runs_very2/m5out_golden_trace --num-sims 400 --parallel 6 --num-faults 6 --first-delay 0 --tick-start 2605454415000 --delay 50000 --num-bits 2 --outdir-prefix ./paper_runs/runs_very2/reg_random_verify_6 --debug --diff-trace --cpu TIMING

echo "-------------------------------------------------------"
echo "Section: v3 - byteArrayCompare (inlined)"
echo "-------------------------------------------------------"

#python3 runner/campaign_manager.py random --gem5 ./gem5/build/RISCV/gem5.opt --opensbi ./image/fw_jump.elf --disk ./paper_runs/images/riscv_disk_pin_3 --kernel ./image/vmlinux --checkpoint-dir ./paper_runs/runs_very3/boot_checkpoint --golden-outdir ./paper_runs/runs_very3/m5out_golden_trace --num-sims 400 --parallel 6 --num-faults 6 --first-delay 0 --tick-start 2605456064000 --delay 50000 --num-bits 2 --mem-addr-start 0x80000000 --mem-addr-end 0x80010000 --outdir-prefix ./paper_runs/runs_very3/mem_random_byte_6 --debug --diff-trace --cpu TIMING

#python3 runner/campaign_manager.py random --gem5 ./gem5/build/RISCV/gem5.opt --opensbi ./image/fw_jump.elf --disk ./paper_runs/images/riscv_disk_pin_3 --kernel ./image/vmlinux --checkpoint-dir ./paper_runs/runs_very3/boot_checkpoint --golden-outdir ./paper_runs/runs_very3/m5out_golden_trace --num-sims 400 --parallel 6 --num-faults 6 --first-delay 0 --tick-start 2605456064000 --delay 50000 --num-bits 2 --outdir-prefix ./paper_runs/runs_very3/reg_random_byte_6 --debug --diff-trace --cpu TIMING

echo "-------------------------------------------------------"
echo "Section: v3 - verifyPIN"
echo "-------------------------------------------------------"

python3 runner/campaign_manager.py random --gem5 ./gem5/build/RISCV/gem5.opt --opensbi ./image/fw_jump.elf --disk ./paper_runs/images/riscv_disk_pin_3 --kernel ./image/vmlinux --checkpoint-dir ./paper_runs/runs_very3/boot_checkpoint --golden-outdir ./paper_runs/runs_very3/m5out_golden_trace --num-sims 400 --parallel 6 --num-faults 6 --first-delay 0 --tick-start 2605456260000 --delay 50000 --num-bits 2 --mem-addr-start 0x80000000 --mem-addr-end 0x80010000 --outdir-prefix ./paper_runs/runs_very3/mem_random_verify_6 --debug --diff-trace --cpu TIMING

python3 runner/campaign_manager.py random --gem5 ./gem5/build/RISCV/gem5.opt --opensbi ./image/fw_jump.elf --disk ./paper_runs/images/riscv_disk_pin_3 --kernel ./image/vmlinux --checkpoint-dir ./paper_runs/runs_very3/boot_checkpoint --golden-outdir ./paper_runs/runs_very3/m5out_golden_trace --num-sims 400 --parallel 6 --num-faults 6 --first-delay 0 --tick-start 2605456260000 --delay 50000 --num-bits 2 --outdir-prefix ./paper_runs/runs_very3/reg_random_verify_6 --debug --diff-trace --cpu TIMING

echo "-------------------------------------------------------"
echo "Section: v4 - byteArrayCompare"
echo "-------------------------------------------------------"

python3 runner/campaign_manager.py random --gem5 ./gem5/build/RISCV/gem5.opt --opensbi ./image/fw_jump.elf --disk ./paper_runs/images/riscv_disk_pin_4 --kernel ./image/vmlinux --checkpoint-dir ./paper_runs/runs_very4/boot_checkpoint --golden-outdir ./paper_runs/runs_very4/m5out_golden_trace --num-sims 400 --parallel 6 --num-faults 6 --first-delay 0 --tick-start 2605496408000 --delay 50000 --num-bits 2 --mem-addr-start 0x80000000 --mem-addr-end 0x80010000 --outdir-prefix ./paper_runs/runs_very4/mem_random_byte_6 --debug --diff-trace --cpu TIMING

python3 runner/campaign_manager.py random --gem5 ./gem5/build/RISCV/gem5.opt --opensbi ./image/fw_jump.elf --disk ./paper_runs/images/riscv_disk_pin_4 --kernel ./image/vmlinux --checkpoint-dir ./paper_runs/runs_very4/boot_checkpoint --golden-outdir ./paper_runs/runs_very4/m5out_golden_trace --num-sims 400 --parallel 6 --num-faults 6 --first-delay 0 --tick-start 2605496408000 --delay 50000 --num-bits 2 --outdir-prefix ./paper_runs/runs_very4/reg_random_byte_6 --debug --diff-trace --cpu TIMING

echo "-------------------------------------------------------"
echo "Section: v4 - verifyPIN"
echo "-------------------------------------------------------"

python3 runner/campaign_manager.py random --gem5 ./gem5/build/RISCV/gem5.opt --opensbi ./image/fw_jump.elf --disk ./paper_runs/images/riscv_disk_pin_4 --kernel ./image/vmlinux --checkpoint-dir ./paper_runs/runs_very4/boot_checkpoint --golden-outdir ./paper_runs/runs_very4/m5out_golden_trace --num-sims 400 --parallel 6 --num-faults 6 --first-delay 0 --tick-start 2605495983000 --delay 50000 --num-bits 2 --mem-addr-start 0x80000000 --mem-addr-end 0x80010000 --outdir-prefix ./paper_runs/runs_very4/mem_random_verify_6 --debug --diff-trace --cpu TIMING

python3 runner/campaign_manager.py random --gem5 ./gem5/build/RISCV/gem5.opt --opensbi ./image/fw_jump.elf --disk ./paper_runs/images/riscv_disk_pin_4 --kernel ./image/vmlinux --checkpoint-dir ./paper_runs/runs_very4/boot_checkpoint --golden-outdir ./paper_runs/runs_very4/m5out_golden_trace --num-sims 400 --parallel 6 --num-faults 6 --first-delay 0 --tick-start 2605495983000 --delay 50000 --num-bits 2 --outdir-prefix ./paper_runs/runs_very4/reg_random_verify_6 --debug --diff-trace --cpu TIMING

echo "-------------------------------------------------------"
echo "Section: v5 - byteArrayCompare"
echo "-------------------------------------------------------"

python3 runner/campaign_manager.py random --gem5 ./gem5/build/RISCV/gem5.opt --opensbi ./image/fw_jump.elf --disk ./paper_runs/images/riscv_disk_pin_5 --kernel ./image/vmlinux --checkpoint-dir ./paper_runs/runs_very5/boot_checkpoint --golden-outdir ./paper_runs/runs_very5/m5out_golden_trace --num-sims 400 --parallel 6 --num-faults 6 --first-delay 0 --tick-start 2605501398000 --delay 50000 --num-bits 2 --mem-addr-start 0x80000000 --mem-addr-end 0x80010000 --outdir-prefix ./paper_runs/runs_very5/mem_random_byte_6 --debug --diff-trace --cpu TIMING

python3 runner/campaign_manager.py random --gem5 ./gem5/build/RISCV/gem5.opt --opensbi ./image/fw_jump.elf --disk ./paper_runs/images/riscv_disk_pin_5 --kernel ./image/vmlinux --checkpoint-dir ./paper_runs/runs_very5/boot_checkpoint --golden-outdir ./paper_runs/runs_very5/m5out_golden_trace --num-sims 400 --parallel 6 --num-faults 6 --first-delay 0 --tick-start 2605501398000 --delay 50000 --num-bits 2 --outdir-prefix ./paper_runs/runs_very5/reg_random_byte_6 --debug --diff-trace --cpu TIMING

echo "-------------------------------------------------------"
echo "Section: v5 - verifyPIN"
echo "-------------------------------------------------------"

python3 runner/campaign_manager.py random --gem5 ./gem5/build/RISCV/gem5.opt --opensbi ./image/fw_jump.elf --disk ./paper_runs/images/riscv_disk_pin_5 --kernel ./image/vmlinux --checkpoint-dir ./paper_runs/runs_very5/boot_checkpoint --golden-outdir ./paper_runs/runs_very5/m5out_golden_trace --num-sims 400 --parallel 6 --num-faults 6 --first-delay 0 --tick-start 2605500827000 --delay 50000 --num-bits 2 --mem-addr-start 0x80000000 --mem-addr-end 0x80010000 --outdir-prefix ./paper_runs/runs_very5/mem_random_verify_6 --debug --diff-trace --cpu TIMING

python3 runner/campaign_manager.py random --gem5 ./gem5/build/RISCV/gem5.opt --opensbi ./image/fw_jump.elf --disk ./paper_runs/images/riscv_disk_pin_5 --kernel ./image/vmlinux --checkpoint-dir ./paper_runs/runs_very5/boot_checkpoint --golden-outdir ./paper_runs/runs_very5/m5out_golden_trace --num-sims 400 --parallel 6 --num-faults 6 --first-delay 0 --tick-start 2605500827000 --delay 50000 --num-bits 2 --outdir-prefix ./paper_runs/runs_very5/reg_random_verify_6 --debug --diff-trace --cpu TIMING

echo "-------------------------------------------------------"
echo "Section: v6 - byteArrayCompare (inlined)"
echo "-------------------------------------------------------"

python3 runner/campaign_manager.py random --gem5 ./gem5/build/RISCV/gem5.opt --opensbi ./image/fw_jump.elf --disk ./paper_runs/images/riscv_disk_pin_6 --kernel ./image/vmlinux --checkpoint-dir ./paper_runs/runs_very6/boot_checkpoint --golden-outdir ./paper_runs/runs_very6/m5out_golden_trace --num-sims 400 --parallel 6 --num-faults 6 --first-delay 0 --tick-start 2605460336000 --delay 50000 --num-bits 2 --mem-addr-start 0x80000000 --mem-addr-end 0x80010000 --outdir-prefix ./paper_runs/runs_very6/mem_random_byte_6 --debug --diff-trace --cpu TIMING

python3 runner/campaign_manager.py random --gem5 ./gem5/build/RISCV/gem5.opt --opensbi ./image/fw_jump.elf --disk ./paper_runs/images/riscv_disk_pin_6 --kernel ./image/vmlinux --checkpoint-dir ./paper_runs/runs_very6/boot_checkpoint --golden-outdir ./paper_runs/runs_very6/m5out_golden_trace --num-sims 400 --parallel 6 --num-faults 6 --first-delay 0 --tick-start 2605460336000 --delay 50000 --num-bits 2 --outdir-prefix ./paper_runs/runs_very6/reg_random_byte_6 --debug --diff-trace --cpu TIMING

echo "-------------------------------------------------------"
echo "Section: v6 - verifyPIN"
echo "-------------------------------------------------------"

python3 runner/campaign_manager.py random --gem5 ./gem5/build/RISCV/gem5.opt --opensbi ./image/fw_jump.elf --disk ./paper_runs/images/riscv_disk_pin_6 --kernel ./image/vmlinux --checkpoint-dir ./paper_runs/runs_very6/boot_checkpoint --golden-outdir ./paper_runs/runs_very6/m5out_golden_trace --num-sims 400 --parallel 6 --num-faults 6 --first-delay 0 --tick-start 2605460171000 --delay 50000 --num-bits 2 --mem-addr-start 0x80000000 --mem-addr-end 0x80010000 --outdir-prefix ./paper_runs/runs_very6/mem_random_verify_6 --debug --diff-trace --cpu TIMING

python3 runner/campaign_manager.py random --gem5 ./gem5/build/RISCV/gem5.opt --opensbi ./image/fw_jump.elf --disk ./paper_runs/images/riscv_disk_pin_6 --kernel ./image/vmlinux --checkpoint-dir ./paper_runs/runs_very6/boot_checkpoint --golden-outdir ./paper_runs/runs_very6/m5out_golden_trace --num-sims 400 --parallel 6 --num-faults 6 --first-delay 0 --tick-start 2605460171000 --delay 50000 --num-bits 2 --outdir-prefix ./paper_runs/runs_very6/reg_random_verify_6 --debug --diff-trace --cpu TIMING

echo "-------------------------------------------------------"
echo "Section: v7 - byteArrayCompare (inlined)"
echo "-------------------------------------------------------"

python3 runner/campaign_manager.py random --gem5 ./gem5/build/RISCV/gem5.opt --opensbi ./image/fw_jump.elf --disk ./paper_runs/images/riscv_disk_pin_7 --kernel ./image/vmlinux --checkpoint-dir ./paper_runs/runs_very7/boot_checkpoint --golden-outdir ./paper_runs/runs_very7/m5out_golden_trace --num-sims 400 --parallel 6 --num-faults 6 --first-delay 0 --tick-start 2605500362000 --delay 50000 --num-bits 2 --mem-addr-start 0x80000000 --mem-addr-end 0x80010000 --outdir-prefix ./paper_runs/runs_very7/mem_random_byte_6 --debug --diff-trace --cpu TIMING

python3 runner/campaign_manager.py random --gem5 ./gem5/build/RISCV/gem5.opt --opensbi ./image/fw_jump.elf --disk ./paper_runs/images/riscv_disk_pin_7 --kernel ./image/vmlinux --checkpoint-dir ./paper_runs/runs_very7/boot_checkpoint --golden-outdir ./paper_runs/runs_very7/m5out_golden_trace --num-sims 400 --parallel 6 --num-faults 6 --first-delay 0 --tick-start 2605500362000 --delay 50000 --num-bits 2 --outdir-prefix ./paper_runs/runs_very7/reg_random_byte_6 --debug --diff-trace --cpu TIMING

echo "-------------------------------------------------------"
echo "Section: v7 - verifyPIN"
echo "-------------------------------------------------------"

python3 runner/campaign_manager.py random --gem5 ./gem5/build/RISCV/gem5.opt --opensbi ./image/fw_jump.elf --disk ./paper_runs/images/riscv_disk_pin_7 --kernel ./image/vmlinux --checkpoint-dir ./paper_runs/runs_very7/boot_checkpoint --golden-outdir ./paper_runs/runs_very7/m5out_golden_trace --num-sims 400 --parallel 6 --num-faults 6 --first-delay 0 --tick-start 2605499909000 --delay 50000 --num-bits 2 --mem-addr-start 0x80000000 --mem-addr-end 0x80010000 --outdir-prefix ./paper_runs/runs_very7/mem_random_verify_6 --debug --diff-trace --cpu TIMING

python3 runner/campaign_manager.py random --gem5 ./gem5/build/RISCV/gem5.opt --opensbi ./image/fw_jump.elf --disk ./paper_runs/images/riscv_disk_pin_7 --kernel ./image/vmlinux --checkpoint-dir ./paper_runs/runs_very7/boot_checkpoint --golden-outdir ./paper_runs/runs_very7/m5out_golden_trace --num-sims 400 --parallel 6 --num-faults 6 --first-delay 0 --tick-start 2605499909000 --delay 50000 --num-bits 2 --outdir-prefix ./paper_runs/runs_very7/reg_random_verify_6 --debug --diff-trace --cpu TIMING

echo "-------------------------------------------------------"
echo "All simulation campaigns completed!"
echo "Finished at: $(date)"
echo "-------------------------------------------------------"

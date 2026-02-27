# InjectV

Fault injection on RISC-V architectures using GEM V microarchitectural simulator

## Current trace and preprocessing workflow

Generate a golden trace with MMU translation logs:

```bash
python3 ./runner/campaign_manager.py golden \
	--checkpoint-dir test_run/boot_checkpoint_v0 \
	--opensbi ./image/fw_jump.elf \
	--disk ./image/riscv_disk_pin_0 \
	--kernel ./image/vmlinux \
	--gem5 ./gem5/build/RISCV/gem5.opt \
	--outdir test_run/m5out_golden_v0 \
	--gem5-debug-flags "TLBVerbose,MMU" \
	--gem5-debug-file trace
```

Then run ranked preprocessing:

```bash
python3 tooling/registerFaultFinderV3.py \
	--elf image/vmlinux \
	--trace test_run/m5out_golden_v0/instance_0/trace \
	--out ranked_CIP_v0.json \
	--gen-faults \
	--faults-out fault_file \
	--tick-advance 100000
```

Notes:

- Preprocessing accepts traces with or without translation lines.
- When translation lines are present in `--trace`, `physical_address` is auto-extracted.
- Generated fault files are grouped by candidate using `#<candidate_id>`.
- NOP-derived memory faults are emitted only for exact single-run cases.

## Campaing manager usage examples : 

### Running the first boot : 

```
python3 ./runner/campaign_manager.py prepare --checkpoint-dir test_run/boot_checkpoint --opensbi ./image/opensbi/build/platform/generic/firmware/fw_jump.elf     --disk ./image/riscv_disk     --kernel ./image/linux/vmlinux --gem5 ./gem5/build/RISCV/gem5.opt --outdir test_run/m5out_boot
```

### Running the golden run without full trace :

```
python3 ./runner/campaign_manager.py golden --checkpoint-dir test_run/boot_checkpoint --opensbi ./image/opensbi/build/platform/generic/firmware/fw_jump.elf     --disk ./image/riscv_disk     --kernel ./image/linux/vmlinux --gem5 ./gem5/build/RISCV/gem5.opt --outdir test_run/m5out_golden
```

**To have the full trace of the run workload:**

Add `--debug` at the end of the previous command.

### Running a random fault workload :

```
python3 ./runner/campaign_manager.py random     --opensbi ./image/opensbi/build/platform/generic/firmware/fw_jump.elf     --disk ./image/riscv_disk     --kernel ./image/linux/vmlinux --gem5 ./gem5/build/RISCV/gem5.opt     --checkpoint-dir test_run/boot_checkpoint     --num-faults 3 --first-delay 100 --tick-start 641522475000 --delay 50000 --num-bits 2     --parallel 3 --num-sims 1 --outdir-prefix test_run/random --golden-outdir test_run/m5out_golden/
```

This will launch a random fault campaign with 1 test and max 3 parallel, this is due to memory requirements : (1 simulation can go upwards of 8GB of ram).

The seed for the parameter generation can be provided with `--seed` to ensure repetability.

### Running a precise fault workload :

```
 python3 ./runner/campaign_manager.py precise     --opensbi ./image/opensbi/build/platform/generic/firmware/fw_jump.elf     --disk ./image/riscv_disk     --kernel ./image/linux/vmlinux     --gem5 ./gem5/build/RISCV/gem5.opt     --checkpoint-dir test_run/boot_checkpoint     --parallel 3     --outdir-prefix test_run/precise     --fault-list-file ./image/fault_file --golden-outdir /test_run/m5out_golden/ 
```

This uses a fault file where the faults are described. Multiple fault in the same test are possible, but these will have the same target as the first one, but will be applied with a delay from the first one.



# Test campaigns

Run prepare: 
```bash
python3 ./runner/campaign_manager.py prepare --checkpoint-dir ./test_run/verifyPIN_0/boot_checkpoint --opensbi ./image/fw_jump.elf --disk ./image/riscv_disk --kernel ./image/vmlinux --gem5 ./gem5/build/RISCV/gem5.opt --outdir test_run/verifyPIN_0/m5out_boot
```

Run golden without trace:
```bash
python3 ./runner/campaign_manager.py golden --checkpoint-dir test_run/verifyPIN_0/boot_checkpoint --opensbi ./image/fw_jump.elf --disk ./image/riscv_disk --kernel ./image/vmlinux --gem5 ./gem5/build/RISCV/gem5.opt --outdir test_run/verifyPIN_0/m5out_golden

```

Run golden with trace :
```bash
python3 ./runner/campaign_manager.py golden --checkpoint-dir test_run/verifyPIN_0/boot_checkpoint --opensbi ./image/fw_jump.elf --disk ./image/riscv_disk --kernel ./image/vmlinux --gem5 ./gem5/build/RISCV/gem5.opt --outdir test_run/verifyPIN_0/m5out_golden_trace --debug
```

Run prepare v4:
```bash
python3 ./runner/campaign_manager.py prepare --checkpoint-dir ./test_run/verifyPIN_4/boot_checkpoint --opensbi ./image/fw_jump.elf --disk ./image/riscv_disk_pin_4 --kernel ./image/vmlinux --gem5 ./gem5/build/RISCV/gem5.opt --outdir test_run/verifyPIN_4/m5out_boot
```

Run golden without trace v4:
```bash
python3 ./runner/campaign_manager.py golden --checkpoint-dir test_run/verifyPIN_4/boot_checkpoint --opensbi ./image/fw_jump.elf --disk ./image/riscv_disk_pin_4 --kernel ./image/vmlinux --gem5 ./gem5/build/RISCV/gem5.opt --outdir test_run/verifyPIN_4/m5out_golden

```

Run golden with trace v4:
```bash
python3 ./runner/campaign_manager.py golden --checkpoint-dir test_run/verifyPIN_4/boot_checkpoint --opensbi ./image/fw_jump.elf --disk ./image/riscv_disk_pin_4 --kernel ./image/vmlinux --gem5 ./gem5/build/RISCV/gem5.opt --outdir test_run/verifyPIN_4/m5out_golden_trace --debug
```


## VerifyPIN_0

3 campaigns: 

### main : done

Context: 

```

```

Launch command:

```bash
python3 ./runner/campaign_manager.py random     --opensbi ./image/fw_jump.elf     --disk ./image/riscv_disk     --kernel ./image/vmlinux --gem5 ./gem5/build/RISCV/gem5.opt     --checkpoint-dir test_run/verifyPIN_0/boot_checkpoint     --num-faults 8 --first-delay 100 --tick-start 641434903000 --delay 2000 --num-bits 1     --parallel 3 --num-sims 600 --outdir-prefix test_run/verifyPIN_0/random_main --golden-outdir test_run/verifyPIN_0/m5out_golden/ --seed 123456789
```

### verifyPIN : Done

Context:

```

```

Launch command:

```bash
python3 ./runner/campaign_manager.py random     --opensbi ./image/fw_jump.elf     --disk ./image/riscv_disk     --kernel ./image/vmlinux --gem5 ./gem5/build/RISCV/gem5.opt     --checkpoint-dir test_run/verifyPIN_0/boot_checkpoint     --num-faults 8 --first-delay 100 --tick-start 641435386000 --delay 2000 --num-bits 1     --parallel 4 --num-sims 400 --outdir-prefix test_run/verifyPIN_0/random_verifyPIN --golden-outdir test_run/verifyPIN_0/m5out_golden/ --seed 123456789
```

### byteArrayCompare : 35 : done

Context:

```

```

Launch command:

```bash
python3 ./runner/campaign_manager.py random     --opensbi ./image/fw_jump.elf     --disk ./image/riscv_disk     --kernel ./image/vmlinux --gem5 ./gem5/build/RISCV/gem5.opt     --checkpoint-dir test_run/verifyPIN_0/boot_checkpoint     --num-faults 8 --first-delay 100 --tick-start 641435616000 --delay 2000 --num-bits 1     --parallel 4 --num-sims 400 --outdir-prefix test_run/verifyPIN_0/random_byteCmp --golden-outdir test_run/verifyPIN_0/m5out_golden/ --seed 123456789
```

## VerifyPIN_4

3 campaigns: 

### main : Done

Context: 

```bash

```

Launch command:

```bash
python3 ./runner/campaign_manager.py random     --opensbi ./image/fw_jump.elf     --disk ./image/riscv_disk_pin_4     --kernel ./image/vmlinux --gem5 ./gem5/build/RISCV/gem5.opt     --checkpoint-dir test_run/verifyPIN_4/boot_checkpoint     --num-faults 8 --first-delay 100 --tick-start 641471940000 --delay 2000 --num-bits 1     --parallel 3 --num-sims 400 --outdir-prefix test_run/verifyPIN_4/random_main --golden-outdir test_run/verifyPIN_4/m5out_golden/ --seed 123456789
```

### verifyPIN : 36 done

Context:

```

```

Launch command:

```bash
python3 ./runner/campaign_manager.py random     --opensbi ./image/fw_jump.elf     --disk ./image/riscv_disk_pin_4     --kernel ./image/vmlinux --gem5 ./gem5/build/RISCV/gem5.opt     --checkpoint-dir test_run/verifyPIN_4/boot_checkpoint     --num-faults 8 --first-delay 100 --tick-start 641472545000 --delay 2000 --num-bits 1     --parallel 4 --num-sims 400 --outdir-prefix test_run/verifyPIN_4/random_verifyPIN --golden-outdir test_run/verifyPIN_4/m5out_golden/ --seed 123456789
```

### byteArrayCompare (no extern function in v4 similar job) : 49 : done

Context:

```

```

Launch command:

```bash
python3 ./runner/campaign_manager.py random     --opensbi ./image/fw_jump.elf     --disk ./image/riscv_disk_pin_4     --kernel ./image/vmlinux --gem5 ./gem5/build/RISCV/gem5.opt     --checkpoint-dir test_run/verifyPIN_4/boot_checkpoint     --num-faults 8 --first-delay 100 --tick-start 641472756000 --delay 2000 --num-bits 1     --parallel 4 --num-sims 400 --outdir-prefix test_run/verifyPIN_4/random_byteCmp --golden-outdir test_run/verifyPIN_4/m5out_golden/ --seed 123456789
```


### verifyPIN : 55 DONE

```bash
python3 ./runner/campaign_manager.py random     --opensbi ./image/fw_jump.elf     --disk ./image/riscv_disk_pin_4     --kernel ./image/vmlinux --gem5 ./gem5/build/RISCV/gem5.opt     --checkpoint-dir test_run/verifyPIN_4/boot_checkpoint     --num-faults 8 --first-delay 100 --tick-start 641473110000 --delay 2000 --num-bits 1     --parallel 4 --num-sims 400 --outdir-prefix test_run/verifyPIN_4/random_verifyPIN_2 --golden-outdir test_run/verifyPIN_4/m5out_golden/ --seed 123456789
```





# Extra runs : 

## VerifyPIN_0 precise:

```bash

python3 ./runner/campaign_manager.py precise     --opensbi ./image/fw_jump.elf     --disk ./image/riscv_disk     --kernel ./image/vmlinux --gem5 ./gem5/build/RISCV/gem5.opt     --checkpoint-dir test_run/verifyPIN_0/boot_checkpoint     --parallel 3 --outdir-prefix test_run/verifyPIN_0/precise_ptc --golden-outdir test_run/verifyPIN_0/m5out_golden/ --fault-list-file ./fault_file


```

```bash
python3 ./runner/campaign_manager.py precise     --opensbi ./image/fw_jump.elf     --disk ./image/riscv_disk     --kernel ./image/vmlinux --gem5 ./gem5/build/RISCV/gem5.opt     --checkpoint-dir test_run/verifyPIN_0/boot_checkpoint     --parallel 3 --outdir-prefix test_run/verifyPIN_0/precise_ptc --golden-outdir test_run/verifyPIN_0/m5out_golden/ --fault-list-file ./fault_file
```

seed : 

1759506734

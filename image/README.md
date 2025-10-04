# Requirements : 
- Linux Kernel : 6.8
- Binary to inject : in this case FISSC VerifyPIN
- BusyBox : program and utilities 1.36.1 need fix for menuconfig
- UcanLinux : BusyBOX config
- OpenSBI : 1.3.1
- m5 executable : gem5 v25

## Linux kernel : 
```
git clone --depth 1 --branch v6.8 https://git.kernel.org/pub/scm/linux/kernel/git/stable/linux.git
```

## BusyBOX : 
```
git clone --branch 1_36_stable git://busybox.net/busybox.git
```

## OpenSBI : 
```
git clone https://github.com/riscv-software-src/opensbi
cd opensbi
git checkout v1.3.1
```

## UcanLinux
```
git clone https://github.com/UCanLinux/riscv64-sample
```

## Cross compile toolchain for RISCV
In theory already present in the singularity containter used for the builds but we need the lib content for the guest
```
git clone https://github.com/riscv/riscv-gnu-toolchain
cd riscv-gnu-toolchain
#figure out version
```
For using the singularity ubuntu-based container libs follow trough RootFS steps:


## Process 

Launch the singularity shell openSBI.sif
```
cd linux 
make ARCH=riscv CROSS_COMPILE=riscv64-unknown-linux-gnu- defconfig
make ARCH=riscv CROSS_COMPILE=riscv64-unknown-linux-gnu-  all -j$(nproc)
```
vmlinux should be ready [v]

```
cd ../opensbi
make PLATFORM=generic FW_JUMP=y FW_JUMP_ADDR=0x80200000 FW_JUMP_FDT_ADDR=0x87e00000 CROSS_COMPILE=riscv64-unknown-linux-gnu- -j`nproc`
```
Now we have opensbi the fw_jump.elf is in `opensbi/build/platform/generic/firmware/fw_jump.elf`

```
cd ../busybox
make menuconfig
cp ../riscv64-sample/busybox.config ./.config
make menuconfig //Then disable TC Networking Utilities -> tc (8.3kb) save and exit
make CROSS_COMPILE=riscv64-unknown-linux-gnu- all -j$(nproc)
make CROSS_COMPILE=riscv64-unknown-linux-gnu- install
```

Now we need the RootFS : 
```
cd ..
mkdir RootFS
cd RootFS
cp -a ../riscv64-sample/skeleton/* .

# copy binaries from compiled busybox
cp -a ../busybox/_install/* .

# install modules from linux kernel compiled above
cd ../linux
make ARCH=riscv CROSS_COMPILE=riscv64-unknown-linux-gnu- INSTALL_MOD_PATH=../RootFS modules_install

# install lib from the toolchain built above
# in this case we just copy from ubuntu container ones to remain consistent with build
cd ../RootFS
cp -a /usr/riscv64-linux-gnu/lib ./lib

# create empty directories
mkdir dev home mnt proc sys tmp var
cd etc/network
mkdir if-down.d  if-post-down.d  if-pre-up.d  if-up.d

```

Now from inside the singularity shell for building gem5
```
# build m5 util for riscv and move
# it to the root file system as well
cd gem5/util/m5
scons build/riscv/out/m5 #You need to be in your 
cp build/riscv/out/m5 ../../../image/RootFS/sbin/ #This depends on dir structure
```

Now for FISSC/VerifyPin_0

```
cd path_to_verifypin_0
#use the updated makefile for riscv
make RISCV_CC=riscv64-unknown-linux-gnu-gcc riscv-auth
#go to RootFS dir
mkdir -p root/usr/local/bin
cp ../..../verifypin_0 root/usr/local/bin/
chmod 0755 root/usr/local/bin/verifypin_0

```

Create a init script for now : 

```bash

#!/bin/sh
echo "[guest] Running VerifyPIN..."
/usr/local/bin/verifypin_0
ret=$?
echo "[guest] VerifyPIN exited with code $ret"
/sbin/m5 exit

```

place it in image folder : 

```
mkdir RootFS/etc/init.d
cp S90verifypin RootFS/etc/init.d/
chmod 755 RootFS/etc/init.d/S90verifypin
```
## Image creation
```
cd ../../../
dd if=/dev/zero of=riscv_disk bs=1M count=512
```

File system : 

```
#Exit the container may be necessary for sudo
mkfs.ext2 -L riscv-rootfs riscv_disk

sudo mkdir /mnt/rootfs
sudo mount riscv_disk /mnt/rootfs

sudo cp -a RootFS/* /mnt/rootfs

sudo chown -R -h root:root /mnt/rootfs/
df /mnt/rootfs
sudo umount /mnt/rootfs
```

Done !



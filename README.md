# uniLoader for Samsung Galaxy S III alpha (SC-03E / Exynos 4412)

Companion ARMv7 bootstrap loader for [xnu-SC03E](../xnu-SC03E), bringing the NTT docomo Samsung Galaxy S III alpha (`SC-03E`, `MACH_M3_JPN_DCM`, Exynos 4412 Quad Cortex-A9, 2 GiB RAM, 720×1280 HD Super AMOLED S6E8AA0 MIPI-DSI, Mali-400 MP4) to full feature parity with `uniloader-S2I9100` (Wave 38A-2 / Stage 4).

## Hardware Map & Key Differences from GT-I9100 (Exynos 4210)
- **DRAM & Framebuffer Carveout**: `CONFIG_XNU_PHYS_BASE=0x40000000`, `CONFIG_XNU_MEMSIZE=0x1EB00000` (491 MiB: `0x40000000..0x5EB00000`), ending cleanly below S-Boot's live 720×1280 ARGB8888 scanout (`s3cfb.bootloaderfb=0x5EC00000..0x5EF84000`). Warm-reset persistent forensic/panic page lives at `0x5F000000`.
- **Display Policy**: Adopt-don't-drive over FIMD0 (`0x11C00000`) -> MIPI-DSIM0 (`0x11C80000`) -> S6E8AA0 in continuous RGB Video Mode. Never touches `0x11C001A4` (I80 trigger) or LD9040 SPI.
- **USB OTG CDC ACM (`0x12480000`)**: Exynos 4412 USB2 PHY (`SYSREG+0x21C=0`, `PMU+0x704|=1`, `PHYCLK=0x5`, `PHYPWR&=~0x29`, `PHYRST=0x7->0`), enumerating as `VID 0x0525 PID 0xA4A7`, serial `SC03E-OS7`.
- **iOS 7.1.2 Userland (`11D257`)**: Boots with `ios7lab_vmabi=1 i9100control=1 i9100panicrecovery=1` and Apple DeviceTree `/chosen/display-scale = uint32(2)` (`360×640` pt `@2x` = native `720×1280` px).
- **Safe Dual-Partition Deployment**: Packaged as an Android v0 image (`out/boot.img`, `<= 8 MiB`, `kaddr=0x40008000`) for `RECOVERY` (`/dev/block/mmcblk0p9`), leaving stock Android `BOOT` (`/dev/block/mmcblk0p8`) completely untouched.

## Build

```sh
python3 scripts/build-sc03e.py --xnu ../xnu-SC03E --jobs 6 --mali-gl-shim --perf-strip --input-test
```

Outputs `out/zImage`, `out/boot.img`, `out/mach_kernel`, `out/mach_kernel.sys`, `out/assym.s`, and `out/manifest.json` (plus `out/boot.tar` / `out/zImage.tar` with `--archives`).

## Live Control & Screen Capture (Linux Host)

```sh
python3 scripts/sc03e/forensic-session.py --frame2-out out/screen.png ping status root-status threads
```

#!/usr/bin/env python3
"""Build sibling xnu-SC03E and uniloader-SC03E into SC-03E zImage + Android boot.img."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tarfile
import uuid


def run(*command, cwd, env=None):
    print("+", " ".join(map(str, command)), flush=True)
    subprocess.run(list(map(str, command)), cwd=cwd, env=env, check=True)


def git_head(path: Path):
    try:
        head = subprocess.check_output(
            ["git", "-C", str(path), "rev-parse", "HEAD"], stderr=subprocess.DEVNULL
        ).decode().strip()
        dirty = bool(subprocess.check_output(["git", "-C", str(path), "status", "--porcelain"]))
        return {"commit": head, "dirty": dirty}
    except Exception:
        return {"commit": None, "dirty": True}


def kernel_identity(kernel: Path):
    data = kernel.read_bytes()
    if struct.unpack_from("<I", data)[0] != 0xFEEDFACE:
        raise ValueError("Expected 32-bit Mach-O kernel")
    result = {}
    cursor = 28
    for _ in range(struct.unpack_from("<I", data, 16)[0]):
        command, size = struct.unpack_from("<II", data, cursor)
        if size < 8 or cursor + size > len(data):
            raise ValueError("Invalid Mach-O load command")
        if command == 0x1B:
            result["uuid"] = str(uuid.UUID(bytes=data[cursor + 8 : cursor + 24])).upper()
        if command == 5:
            result["entry_vm"] = hex(struct.unpack_from("<I", data, cursor + 16 + 15 * 4)[0])
        cursor += size
    if set(result) != {"uuid", "entry_vm"}:
        raise ValueError("Kernel has no UUID or LC_UNIXTHREAD entry")
    return result


def resolve_cross_prefix():
    env_prefix = os.environ.get("SC03E_CROSS_COMPILE") or os.environ.get("CROSS_COMPILE")
    if env_prefix:
        return env_prefix
    candidates = [
        "/home/zhangzs/toolchain/usr/bin/arm-linux-gnueabihf-",
        "arm-linux-gnueabihf-",
        "arm-none-eabi-",
    ]
    for cand in candidates:
        if shutil.which(cand + "gcc"):
            return cand
    return "arm-none-eabi-"


def main():
    loader = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--xnu", type=Path, default=loader.parent / "xnu-SC03E")
    parser.add_argument("--jobs", type=int, default=6)
    parser.add_argument("--skip-kernel", action="store_true")
    parser.add_argument("--extra-cmdline", default="")
    parser.add_argument(
        "--display-scale",
        type=int,
        choices=(1, 2),
        default=None,
        help="DeviceTree /chosen/display-scale uint32 value (default 2 for 720x1280 @2x, auto 1 with --canvas-360)",
    )
    parser.add_argument(
        "--canvas-360",
        action="store_true",
        help="Use 360x640 @1x logical canvas with 2x2 dirty-row upscaling to 720x1280 (appends sc03ecanvas360=1, sets display-scale=1)",
    )
    parser.add_argument("--mali-267", action="store_true", help="Append i9100mali267=1")
    parser.add_argument("--mali-gl-shim", action="store_true", help="Append mali_gl_shim=1")
    parser.add_argument("--display-zc", action="store_true", help="Append display_zc=1")
    parser.add_argument("--l2-cache", action="store_true", help="Append i9100l2cache=1")
    parser.add_argument("--perf-strip", action="store_true", help="Append i9100perf=1")
    parser.add_argument("--input-test", action="store_true", help="Append i9100inputtest=1")
    parser.add_argument(
        "--aks-development",
        action="store_true",
        help="Append i9100aksdev=1 for explicit AppleKeyStore unlocked development state",
    )
    parser.add_argument(
        "--setup-dev-finish",
        action="store_true",
        help="Append i9100setupdevfinish=1 so UUID-matched Setup completes via its native _finishBuddy path into SpringBoard",
    )
    parser.add_argument("--smp-stage", type=int, choices=(0, 1, 2, 3, 4), default=0)
    parser.add_argument("--stock-boot", type=Path, default=None, help="Stock SC-03E boot.img to supply S-Boot ramdisk")
    parser.add_argument("--layout-recovery", type=Path, default=None, help="Stock SC-03E recovery.img for header layout")
    parser.add_argument("--archives", action="store_true", help="Also emit Odin .tar archives")
    args = parser.parse_args()

    xnu = args.xnu.resolve()
    if args.jobs < 1 or not (xnu / "osfmk/arm/pmap.c").is_file():
        parser.error("Provide the xnu-SC03E source directory and a positive job count")
    if any(c in args.extra_cmdline for c in '\n\r"\\') or not args.extra_cmdline.isascii():
        parser.error("Extra command line must be single-line ASCII without quotes or backslashes")

    prefix = resolve_cross_prefix()
    for tool in ("make", prefix + "gcc", prefix + "objcopy"):
        if not shutil.which(tool):
            parser.error(f"Required tool not found: {tool}")

    if not args.skip_kernel:
        build_sh = xnu / "tools/build-sc03e.sh"
        if build_sh.is_file():
            env = dict(os.environ, JOBS=str(args.jobs))
            run("bash", build_sh, cwd=xnu, env=env)
        else:
            run("make", "-C", xnu, "TARGET_CONFIGS=RELEASE ARM EXYNOS4412_SC03E", f"-j{args.jobs}", cwd=loader)

    kernel = xnu / "BUILD/obj/RELEASE_ARM_EXYNOS4412_SC03E/mach_kernel"
    symbols = kernel.with_name("mach_kernel.sys")
    assym = kernel.parent / "osfmk/RELEASE/assym.s"
    for needed in (kernel, symbols, assym):
        if not needed.is_file():
            parser.error(f"Kernel or matching symbols missing: {needed}")

    identity = kernel_identity(kernel)
    if kernel_identity(symbols) != identity:
        parser.error("Kernel and unstripped symbols have different identities")

    if args.canvas_360 and args.display_scale == 2:
        parser.error("--canvas-360 conflicts with --display-scale 2")
    effective_display_scale = args.display_scale if args.display_scale is not None else (1 if args.canvas_360 else 2)

    build_tag = hashlib.sha256(kernel.read_bytes()).hexdigest()[:16]
    extra_tokens = [tok for tok in args.extra_cmdline.split() if tok]
    extra_tokens.append(f"_i9100build={build_tag}")
    if args.canvas_360:
        extra_tokens.append("sc03ecanvas360=1")
    if args.mali_267:
        extra_tokens.append("i9100mali267=1")
    if args.mali_gl_shim:
        extra_tokens.append("mali_gl_shim=1")
    if args.display_zc:
        extra_tokens.append("display_zc=1")
    if args.l2_cache:
        extra_tokens.append("i9100l2cache=1")
    if args.perf_strip:
        extra_tokens.append("i9100perf=1")
    if args.input_test:
        extra_tokens.append("i9100inputtest=1")
    if args.aks_development:
        extra_tokens.append("i9100aksdev=1")
    if args.setup_dev_finish:
        extra_tokens.append("i9100setupdevfinish=1")
    if args.smp_stage:
        extra_tokens.append(f"i9100smp={args.smp_stage}")
    effective_extra_cmdline = " ".join(extra_tokens)

    out = loader / "out"
    out.mkdir(exist_ok=True)
    helpers = loader / "scripts/sc03e"

    # Flatten Mach-O and compress as raw LZ4 block for CONFIG_XNU_BLOB_LZ4=y
    raw_path = out / "Image.raw"
    run(
        sys.executable,
        helpers / "mkraw.py",
        "--lz4",
        "--save-raw",
        raw_path,
        kernel,
        loader / "blob/Image",
        cwd=loader,
    )
    shutil.copy2(loader / "blob/Image", out / "Image.lz4")

    # Verify the production C LZ4 decoder decodes our exact compressed kernel byte-for-byte
    host_cc = shutil.which("cc") or shutil.which("gcc")
    if host_cc and (loader / "scripts/i9100/test-lz4.c").is_file():
        lz4_bin = out / "test-lz4"
        run(host_cc, "-O2", "-Iinclude", "scripts/i9100/test-lz4.c", "-o", lz4_bin, cwd=loader)
        run(lz4_bin, out / "Image.lz4", raw_path, cwd=loader)

    run(
        sys.executable,
        helpers / "prepare-payloads.py",
        "--display-scale",
        str(effective_display_scale),
        loader / "blob",
        cwd=loader,
    )

    run("make", "ARCH=arm", f"CROSS_COMPILE={prefix}", "sc03e_defconfig", cwd=loader)
    cfg = loader / ".config"
    if effective_extra_cmdline:
        lines = cfg.read_text().splitlines()
        lines = [
            line[:-1] + " " + effective_extra_cmdline + '"'
            if line.startswith("CONFIG_XNU_CMDLINE=")
            else line
            for line in lines
        ]
        cfg.write_text("\n".join(lines) + "\n")

    # Force reassembly of start.S (.incbin payloads) and recompile load-kernel.c (cmdline)
    (loader / "arch/arm/start.S").touch()
    (loader / "arch/arm/load-kernel.c").touch()
    loader_env = dict(os.environ)
    tc_lib = Path(prefix).parent.parent / "lib/x86_64-linux-gnu"
    if tc_lib.is_dir():
        cur = loader_env.get("LD_LIBRARY_PATH", "")
        loader_env["LD_LIBRARY_PATH"] = f"{tc_lib}:{cur}" if cur else str(tc_lib)
    run("make", "ARCH=arm", f"CROSS_COMPILE={prefix}", f"-j{args.jobs}", cwd=loader, env=loader_env)

    shutil.copy2(loader / "uniLoader", out / "zImage")
    shutil.copy2(kernel, out / "mach_kernel")
    shutil.copy2(symbols, out / "mach_kernel.sys")
    shutil.copy2(assym, out / "assym.s")

    # Always generate boot.img (required for SC-03E RECOVERY partition)
    mkboot_cmd = [sys.executable, helpers / "mkbootimg.py", out / "zImage", out / "boot.img"]
    stock_boot = args.stock_boot
    layout_rec = args.layout_recovery
    default_backup = Path("/home/zhangzs/Projects/xnu/sc-03e/xnu_buckup/sc03e-artifacts-20261203")
    if stock_boot is None and (default_backup / "boot-original.img").is_file():
        stock_boot = default_backup / "boot-original.img"
    if layout_rec is None and (default_backup / "recovery-original.img").is_file():
        layout_rec = default_backup / "recovery-original.img"
    if stock_boot:
        mkboot_cmd += ["--stock-boot", stock_boot]
    if layout_rec:
        mkboot_cmd += ["--layout-recovery", layout_rec]
    run(*mkboot_cmd, cwd=loader)
    names = ["zImage", "boot.img", "mach_kernel", "mach_kernel.sys", "assym.s"]

    if args.archives:
        for archive, image in [("zImage.tar", "zImage"), ("boot.tar", "boot.img")]:
            with tarfile.open(out / archive, "w", format=tarfile.USTAR_FORMAT) as tf:
                tf.add(out / image, arcname=image)
        names += ["zImage.tar", "boot.tar"]

    # Validate final zImage binary properties
    zdata = (out / "zImage").read_bytes()
    magic, zstart, zend = struct.unpack_from("<III", zdata, 0x24)
    assert magic == 0x016F2818 and zstart == 0 and zend == len(zdata), (
        f"Bad SC-03E zImage header: magic={hex(magic)} start={zstart} end={zend} len={len(zdata)}"
    )
    assert (loader / "blob/dtb").read_bytes() in zdata, "DTB missing from zImage"
    assert b"ios7lab_vmabi=1" in zdata, "ios7lab_vmabi=1 missing from SC-03E zImage"
    assert "SC03E-OS7".encode("utf-16le") in zdata, "SC03E-OS7 USB serial missing"

    manifest = {
        "device": "Samsung Galaxy S III alpha (SC-03E / Exynos 4412)",
        "xnu": git_head(xnu),
        "uniloader": git_head(loader),
        "kernel": identity,
        "build_tag": build_tag,
        "extra_cmdline": effective_extra_cmdline,
        "display_scale": args.display_scale,
        "mali_267": args.mali_267,
        "mali_gl_shim": args.mali_gl_shim,
        "display_zc": args.display_zc,
        "l2_cache": args.l2_cache,
        "perf_strip": args.perf_strip,
        "input_test": args.input_test,
        "smp_stage": args.smp_stage,
        "artifacts": {
            name: {
                "size": (out / name).stat().st_size,
                "sha256": hashlib.sha256((out / name).read_bytes()).hexdigest(),
            }
            for name in names
        },
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"SC-03E build PASS: {out} (boot.img={manifest['artifacts']['boot.img']['size']} bytes)")


if __name__ == "__main__":
    main()

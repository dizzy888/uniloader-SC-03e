#!/usr/bin/env python3
"""Package SC-03E uniLoader zImage into an Android v0 RECOVERY/BOOT image.

Matches stock SC-03E recovery-original.img header addresses:
  kernel_addr  = 0x40008000
  ramdisk_addr = 0x41000000
  second_addr  = 0x40F00000
  tags_addr    = 0x40000100
  page_size    = 2048
and enforces the 8 MiB partition limit and SC-03E zImage magic/offset contract.
When --stock-boot and --layout-recovery are provided, copies the proven stock
BOOT ramdisk and RECOVERY header layout (exact SC-03E S-Boot contract); otherwise
embeds a minimal valid gzipped empty cpio ramdisk so S-Boot never sees ramdisk=0.
"""
import argparse
import gzip
import hashlib
from pathlib import Path
import struct

BOOT_MAGIC = b"ANDROID!"
BOOT_PAGE_SIZE = 2048
PARTITION_LIMIT = 8 * 1024 * 1024


def align(value: int, size: int) -> int:
    return (value + size - 1) // size * size


def pad(data: bytes, page_size: int) -> bytes:
    rem = len(data) % page_size
    return data if rem == 0 else data + b"\x00" * (page_size - rem)


def minimal_cpio_gz() -> bytes:
    trailer = b"070701" + b"00000000" * 12 + b"0000000B" + b"00000000" + b"TRAILER!!!\x00"
    trailer = pad(trailer, 4)
    return gzip.compress(trailer, mtime=0)


def make_boot_img(
    kernel_path: Path,
    output_path: Path,
    cmdline: str = "ttySAC2,115200 consoleblank=0 androidboot.hardware=smdk4x12 androidboot.selinux=permissive",
    base: int = 0x40000000,
    partition_limit: int = PARTITION_LIMIT,
    stock_boot: Path | None = None,
    layout_recovery: Path | None = None,
) -> dict:
    kernel_data = kernel_path.read_bytes()
    if len(kernel_data) < 64:
        raise ValueError("Truncated uniLoader zImage")
    magic, start, end = struct.unpack_from("<III", kernel_data, 0x24)
    if magic != 0x016F2818 or start != 0 or end != len(kernel_data):
        raise ValueError(
            f"Invalid SC-03E zImage header: magic={hex(magic)} start={hex(start)} "
            f"end={hex(end)} len={hex(len(kernel_data))}"
        )

    page_size = BOOT_PAGE_SIZE
    if stock_boot and stock_boot.is_file():
        sb = stock_boot.read_bytes()
        if len(sb) < 608 or sb[:8] != BOOT_MAGIC:
            raise ValueError("Invalid --stock-boot image")
        ks, _ka, rs, _ra, ss, _sa, _tags, pg, dt, ver = struct.unpack_from("<10I", sb, 8)
        if pg != page_size or ss or dt or ver:
            raise ValueError("Unsupported --stock-boot layout")
        ramdisk_data = sb[pg + align(ks, pg) : pg + align(ks, pg) + rs]
    else:
        ramdisk_data = minimal_cpio_gz()

    kernel_size = len(kernel_data)
    ramdisk_size = len(ramdisk_data)
    digest = hashlib.sha1(
        kernel_data
        + struct.pack("<I", kernel_size)
        + ramdisk_data
        + struct.pack("<I", ramdisk_size)
        + struct.pack("<I", 0)
    ).digest()

    if layout_recovery and layout_recovery.is_file():
        lr = layout_recovery.read_bytes()
        if len(lr) < page_size or lr[:8] != BOOT_MAGIC:
            raise ValueError("Invalid --layout-recovery image")
        header = bytearray(lr[:page_size])
        struct.pack_into("<I", header, 8, kernel_size)
        struct.pack_into("<I", header, 16, ramdisk_size)
        header[576:608] = digest + bytes(12)
        padded_hdr = bytes(header)
    else:
        kernel_addr = base + 0x00008000   # 0x40008000
        ramdisk_addr = base + 0x01000000  # 0x41000000
        second_addr = base + 0x00F00000   # 0x40F00000
        tags_addr = base + 0x00000100     # 0x40000100
        id_words = struct.unpack("<8I", digest + bytes(12))
        hdr = struct.pack(
            "<8s10I16s512s8I",
            BOOT_MAGIC,
            kernel_size,
            kernel_addr,
            ramdisk_size,
            ramdisk_addr,
            0,
            second_addr,
            tags_addr,
            page_size,
            0,
            0,
            b"uniLoader-sc03e"[:16].ljust(16, b"\x00"),
            cmdline.encode("ascii")[:512].ljust(512, b"\x00"),
            *id_words,
        )
        padded_hdr = pad(hdr, page_size)

    image = padded_hdr + pad(kernel_data, page_size) + pad(ramdisk_data, page_size)
    if len(image) > partition_limit:
        raise ValueError(
            f"SC-03E boot image is {len(image)} bytes, exceeds {partition_limit} byte partition"
        )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_bytes(image)
    info = {
        "path": str(output_path),
        "bytes": len(image),
        "zImage_bytes": kernel_size,
        "ramdisk_bytes": ramdisk_size,
        "sha256": hashlib.sha256(image).hexdigest(),
    }
    print(
        f"Generated SC-03E Android image: {output_path} "
        f"({len(image)} bytes, ramdisk={ramdisk_size} B, sha256={info['sha256'][:16]})"
    )
    return info


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kernel", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--stock-boot", type=Path, default=None)
    parser.add_argument("--layout-recovery", type=Path, default=None)
    parser.add_argument(
        "--cmdline",
        default="ttySAC2,115200 consoleblank=0 androidboot.hardware=smdk4x12 androidboot.selinux=permissive",
    )
    args = parser.parse_args()
    make_boot_img(
        args.kernel,
        args.output,
        cmdline=args.cmdline,
        stock_boot=args.stock_boot,
        layout_recovery=args.layout_recovery,
    )


if __name__ == "__main__":
    main()

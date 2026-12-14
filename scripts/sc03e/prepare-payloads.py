#!/usr/bin/env python3
"""Generate the minimal Samsung Galaxy S III alpha (SC-03E) Apple device tree."""
import argparse
import struct
from pathlib import Path


def property_bytes(name, value):
    encoded = name.encode("ascii")
    if len(encoded) > 31:
        raise ValueError("Device-tree property name is too long")
    return encoded.ljust(32, b"\0") + struct.pack("<I", len(value)) + value + b"\0" * (-len(value) % 4)


def node(properties, children=()):
    return (
        struct.pack("<II", len(properties), len(children))
        + b"".join(property_bytes(name, value) for name, value in properties)
        + b"".join(children)
    )


def device_tree(display_scale=2):
    if display_scale not in (1, 2):
        raise ValueError(f"Unsupported display-scale: {display_scale}; expected 1 or 2")
    # iOS 7.1.2 (11D257 / iPhone3,3) MobileGestalt reads /chosen/display-scale
    # as native uint32. On SC-03E's 720x1280 panel, scale=2 gives 360x640 pt @2x.
    chosen = node([
        ("name", b"chosen\0"),
        ("firmware-version", b"uniLoader-sc03e\0"),
        ("debug-enabled", b"\1"),
        ("display-scale", struct.pack("<I", display_scale)),
        ("display-rotation", struct.pack("<I", 0)),
        ("i9100-prev-boot", bytes(64)),
        ("i9100-boot-source", bytes(32)),
        ("i9100-charge-handoff", bytes(128)),
        ("i9100-charge-epoch", bytes(160)),
    ])
    clcd = node([
        ("name", b"clcd\0"),
        ("compatible", b"clcd,exynos4412\0"),
        ("device_type", b"clcd\0"),
        ("reg", struct.pack("<II", 0x11C00000, 0x10000)),
    ])
    armio = node(
        [
            ("name", b"arm-io\0"),
            ("compatible", b"arm-io,exynos4412\0"),
            ("device_type", b"arm-io\0"),
            ("#address-cells", struct.pack("<I", 1)),
            ("#size-cells", struct.pack("<I", 1)),
            ("ranges", b""),
        ],
        [clcd],
    )
    return node(
        [
            ("name", b"device-tree\0"),
            ("model", b"Samsung Galaxy S III alpha (SC-03E)\0"),
            ("compatible", b"samsung,sc03e\0samsung,midas\0samsung,exynos4412\0"),
            ("region-info", b"LL/A\0"),
        ],
        [chosen, armio],
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("blob_directory", type=Path)
    parser.add_argument("--dt-only", action="store_true", help="Preserve existing ramdisk payload")
    parser.add_argument(
        "--display-scale",
        type=int,
        choices=(1, 2),
        default=2,
        help="DeviceTree /chosen/display-scale uint32 value (default 2 for 720x1280 @2x)",
    )
    args = parser.parse_args()
    args.blob_directory.mkdir(parents=True, exist_ok=True)
    tree = device_tree(display_scale=args.display_scale)
    (args.blob_directory / "dtb").write_bytes(tree)
    if not args.dt_only:
        (args.blob_directory / "ramdisk").write_bytes(b"")
    print(
        f"Generated SC-03E Apple device tree ({len(tree)} bytes), "
        f"display-scale uint32={args.display_scale}"
    )


if __name__ == "__main__":
    main()

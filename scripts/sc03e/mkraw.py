#!/usr/bin/env python3
"""Flatten an ARMv7 Mach-O XNU kernel into raw segments, with optional raw-block LZ4."""
import argparse
import ctypes
import ctypes.util
import hashlib
from pathlib import Path
import struct


def flatten_macho(data: bytes) -> tuple[bytes, int, int]:
    magic, _cpu, _sub, _ft, ncmds, _scmds, _flags = struct.unpack_from("<7I", data, 0)
    if magic != 0xFEEDFACE:
        raise ValueError(f"Expected 32-bit Mach-O kernel, got {hex(magic)}")
    offset = 28
    segments = []
    base_vmaddr = None
    max_vma = 0
    entry_vm = None
    for _ in range(ncmds):
        cmd, cmdsize = struct.unpack_from("<2I", data, offset)
        if cmd == 1:  # LC_SEGMENT
            segname = data[offset + 8 : offset + 24].rstrip(b"\0").decode("ascii", "ignore")
            vmaddr, vmsize, fileoff, filesize = struct.unpack_from("<4I", data, offset + 24)
            segments.append((segname, vmaddr, vmsize, fileoff, filesize))
            if base_vmaddr is None or vmaddr < base_vmaddr:
                base_vmaddr = vmaddr
            if vmaddr + vmsize > max_vma:
                max_vma = vmaddr + vmsize
        elif cmd == 5:  # LC_UNIXTHREAD (ARM r15 = PC at +16 + 15*4)
            entry_vm = struct.unpack_from("<I", data, offset + 16 + 15 * 4)[0]
        offset += cmdsize
    if base_vmaddr is None or entry_vm is None:
        raise ValueError("Mach-O missing segments or LC_UNIXTHREAD entry")
    total_size = max_vma - base_vmaddr
    raw = bytearray(total_size)
    for segname, vmaddr, vmsize, fileoff, filesize in segments:
        seg_off = vmaddr - base_vmaddr
        if filesize > 0:
            raw[seg_off : seg_off + filesize] = data[fileoff : fileoff + filesize]
        print(f"Segment {segname:16}: vmaddr={hex(vmaddr)} vmsize={hex(vmsize)} -> raw_off={hex(seg_off)}")
    if raw[:28] != data[:28]:
        raise ValueError("Mach-O header is not at the start of __TEXT")
    return bytes(raw), entry_vm - base_vmaddr, base_vmaddr


def lz4_block_compress(data: bytes) -> bytes:
    lib_name = ctypes.util.find_library("lz4") or "liblz4.so.1"
    lib = ctypes.CDLL(lib_name)
    lib.LZ4_compressBound.argtypes = [ctypes.c_int]
    lib.LZ4_compressBound.restype = ctypes.c_int
    lib.LZ4_compress_default.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
    lib.LZ4_compress_default.restype = ctypes.c_int
    lib.LZ4_decompress_safe.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
    lib.LZ4_decompress_safe.restype = ctypes.c_int
    src = ctypes.create_string_buffer(data, len(data))
    cap = lib.LZ4_compressBound(len(data))
    dst = ctypes.create_string_buffer(cap)
    csize = lib.LZ4_compress_default(src, dst, len(data), cap)
    if csize <= 0:
        raise RuntimeError("LZ4_compress_default failed")
    check = ctypes.create_string_buffer(len(data))
    dsize = lib.LZ4_decompress_safe(dst, check, csize, len(data))
    if dsize != len(data) or check.raw != data:
        raise RuntimeError("LZ4 round-trip verification failed")
    return dst.raw[:csize]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--lz4", action="store_true", help="Compress flattened image into a raw LZ4 block")
    parser.add_argument("--save-raw", type=Path, help="Also save the uncompressed raw image")
    args = parser.parse_args()
    raw, entry_off, base_vmaddr = flatten_macho(args.source.read_bytes())
    print(f"Flat XNU: base={hex(base_vmaddr)} entry_off={hex(entry_off)} bytes={len(raw)} sha256={hashlib.sha256(raw).hexdigest()[:16]}")
    if args.save_raw:
        args.save_raw.parent.mkdir(parents=True, exist_ok=True)
        args.save_raw.write_bytes(raw)
    args.destination.parent.mkdir(parents=True, exist_ok=True)
    if args.lz4:
        packed = lz4_block_compress(raw)
        args.destination.write_bytes(packed)
        print(f"LZ4 raw block: {args.destination} ({len(packed)} bytes, ratio={len(packed)/len(raw):.3f})")
    else:
        args.destination.write_bytes(raw)
        print(f"Raw image: {args.destination} ({len(raw)} bytes)")


if __name__ == "__main__":
    main()

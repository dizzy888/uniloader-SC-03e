#!/usr/bin/env python3
"""Linux-native I9CTL1 USB CDC ACM control, forensics & FRM2 720x1280 capture for SC-03E.

Speaks the exact I9CTL1 protocol exposed by xnu-SC03E over /dev/ttyACM*
(USB VID 0x0525 PID 0xA4A7, serial SC03E-OS7). Uses only Python stdlib
(termios/fcntl/select/struct/zlib) with zero third-party dependencies.
"""
import argparse
import fcntl
import glob
import os
from pathlib import Path
import re
import select
import struct
import sys
import termios
import time
import zlib

DEVICE_WIDTH = 720
DEVICE_HEIGHT = 1280
FRM2_MAGIC = b"FRM2"
FRM2_HEADER = struct.Struct("<4sHHHHHHI")
MAX_DATA = 32768
TIOCM_DTR = 0x002
TIOCM_RTS = 0x004
TIOCMBIS = 0x5416


def find_cdc_port(preferred=None):
    if preferred:
        return preferred
    for path in sorted(glob.glob("/dev/ttyACM*")):
        name = os.path.basename(path)
        sys_dir = Path(f"/sys/class/tty/{name}/device/..")
        try:
            vid = (sys_dir / "idVendor").read_text().strip().lower()
            pid = (sys_dir / "idProduct").read_text().strip().lower()
            if vid == "0525" and pid == "a4a7":
                return path
        except OSError:
            pass
    acms = sorted(glob.glob("/dev/ttyACM*"))
    return acms[0] if acms else None


def open_cdc_raw(port: str) -> int:
    fd = os.open(port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    attrs = termios.tcgetattr(fd)
    # cfmakeraw equivalent
    attrs[0] &= ~(termios.IGNBRK | termios.BRKINT | termios.PARMRK | termios.ISTRIP |
                  termios.INLCR | termios.IGNCR | termios.ICRNL | termios.IXON)
    attrs[1] &= ~termios.OPOST
    attrs[2] &= ~(termios.CSIZE | termios.PARENB)
    attrs[2] |= termios.CS8 | termios.CLOCAL | termios.CREAD
    attrs[3] &= ~(termios.ECHO | termios.ECHONL | termios.ICANON | termios.ISIG | termios.IEXTEN)
    attrs[4] = termios.B115200
    attrs[5] = termios.B115200
    termios.tcsetattr(fd, termios.TCSANOW, attrs)
    # Assert DTR + RTS so DWC2 CDC ACM sets host_open=1 via SET_CONTROL_LINE_STATE
    fcntl.ioctl(fd, TIOCMBIS, struct.pack("I", TIOCM_DTR | TIOCM_RTS))
    return fd


class CdcSession:
    def __init__(self, port: str, log_file=None):
        self.port = port
        self.fd = open_cdc_raw(port)
        self.seq = 0x70000000 | ((int(time.time() * 100)) & 0x0FFFFFFF)
        self.line = bytearray()
        self.console_lines = []
        self.log_file = log_file

    def close(self):
        if self.fd >= 0:
            os.close(self.fd)
            self.fd = -1

    def drain(self, duration: float = 0.5) -> list[str]:
        out = []
        deadline = time.monotonic() + duration
        while time.monotonic() < deadline:
            r, _, _ = select.select([self.fd], [], [], max(0.01, deadline - time.monotonic()))
            if not r:
                continue
            try:
                chunk = os.read(self.fd, 4096)
            except BlockingIOError:
                continue
            if not chunk:
                break
            for b in chunk:
                if b == 10:
                    text = self.line.rstrip(b"\r").decode("utf-8", "replace")
                    self.line.clear()
                    out.append(text)
                    self.console_lines.append(text)
                    if self.log_file:
                        self.log_file.write(text + "\n")
                        self.log_file.flush()
                else:
                    self.line.append(b)
        return out

    def write_all(self, data: bytes, timeout: float = 5.0) -> None:
        view = memoryview(data)
        sent = 0
        deadline = time.monotonic() + timeout
        while sent < len(view):
            rem = deadline - time.monotonic()
            if rem <= 0:
                raise TimeoutError(f"Timeout writing {len(view)} bytes to {self.port}")
            _, w, _ = select.select([], [self.fd], [], min(0.2, rem))
            if not w:
                continue
            try:
                n = os.write(self.fd, view[sent:])
                if n > 0:
                    sent += n
            except BlockingIOError:
                continue

    def command(self, verb: str, timeout: float = 8.0) -> tuple[str, bytes]:
        self.seq = (self.seq + 1) & 0xFFFFFFFF
        if self.seq == 0:
            self.seq = 1
        seq = self.seq
        wire = f"I9CTL1 {seq:08x} {verb}\n".encode("ascii")
        time.sleep(0.05)
        self.write_all(wire, timeout=min(5.0, timeout))
        prefix = f"I9CTL1 {seq:08x} ".encode("ascii")
        deadline = time.monotonic() + timeout
        reply = None
        remaining = 0
        payload = bytearray()
        while time.monotonic() < deadline:
            r, _, _ = select.select([self.fd], [], [], max(0.02, deadline - time.monotonic()))
            if not r:
                continue
            try:
                chunk = os.read(self.fd, 8192)
            except BlockingIOError:
                continue
            if not chunk:
                break
            pos = 0
            while pos < len(chunk):
                if remaining:
                    take = min(remaining, len(chunk) - pos)
                    payload.extend(chunk[pos : pos + take])
                    remaining -= take
                    pos += take
                    if remaining == 0:
                        return reply, bytes(payload)
                    continue
                b = chunk[pos]
                pos += 1
                if b == 10:
                    raw = bytes(self.line.rstrip(b"\r"))
                    self.line.clear()
                    if raw.startswith(prefix):
                        ans = raw[len(prefix) :].decode("ascii", "replace")
                        reply = ans
                        m = re.fullmatch(r"OK DATA ([0-9a-f]{8}) ([0-9a-f]{8})", ans)
                        if m:
                            size = int(m.group(2), 16)
                            if size == 0:
                                return reply, b""
                            remaining = size
                        else:
                            return reply, b""
                    else:
                        text = raw.decode("utf-8", "replace")
                        self.console_lines.append(text)
                        if self.log_file:
                            self.log_file.write(text + "\n")
                            self.log_file.flush()
                else:
                    self.line.append(b)
        raise TimeoutError(f"Timeout waiting for reply to '{verb}' (seq={seq:08x})")


def decode_rle16(payload: bytes, expected_pixels: int) -> bytes:
    out = bytearray()
    pos = 0
    n = len(payload)
    while pos + 2 <= n and len(out) < expected_pixels * 3:
        hdr = payload[pos] | (payload[pos + 1] << 8)
        pos += 2
        if hdr & 0x8000:
            run = (hdr & 0x7FFF) + 1
            if pos + 2 > n:
                break
            px = payload[pos] | (payload[pos + 1] << 8)
            pos += 2
            r = ((px >> 11) & 0x1F) * 255 // 31
            g = ((px >> 5) & 0x3F) * 255 // 63
            b = (px & 0x1F) * 255 // 31
            out.extend(bytes((r, g, b)) * run)
        else:
            lit = hdr + 1
            for _ in range(lit):
                if pos + 2 > n:
                    break
                px = payload[pos] | (payload[pos + 1] << 8)
                pos += 2
                r = ((px >> 11) & 0x1F) * 255 // 31
                g = ((px >> 5) & 0x3F) * 255 // 63
                b = (px & 0x1F) * 255 // 31
                out.extend((r, g, b))
    return bytes(out[: expected_pixels * 3])


def encode_png_rgb(width: int, height: int, rgb: bytes) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    stride = width * 3
    raw = bytearray()
    for y in range(height):
        raw.append(0)
        raw.extend(rgb[y * stride : (y + 1) * stride])
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(bytes(raw), 6))
        + chunk(b"IEND", b"")
    )


def capture_frame2_png(sess: CdcSession, out_png: Path, scale: int = 2) -> dict:
    y0 = 0
    rgb = bytearray()
    width = height = 0
    bands = 0
    total_wire = 0
    while True:
        reply, data = sess.command(f"frame2 {scale} {y0}", timeout=10.0)
        if not reply.startswith("OK DATA") or len(data) < FRM2_HEADER.size:
            raise RuntimeError(f"Bad frame2 reply at y0={y0}: {reply} ({len(data)} bytes)")
        magic, w, h, by0, rows, sc, flags, plen = FRM2_HEADER.unpack_from(data, 0)
        if magic != FRM2_MAGIC or by0 != y0 or rows == 0:
            raise RuntimeError(f"Bad FRM2 header: magic={magic} w={w} h={h} y0={by0} rows={rows}")
        width, height = w, h
        body = data[FRM2_HEADER.size : FRM2_HEADER.size + plen]
        rgb.extend(decode_rle16(body, w * rows))
        bands += 1
        total_wire += len(data)
        y0 += rows
        if y0 >= h or bands > 256:
            break
    png = encode_png_rgb(width, height, bytes(rgb))
    out_png.parent.mkdir(parents=True, exist_ok=True)
    out_png.write_bytes(png)
    return {"width": width, "height": height, "scale": scale, "bands": bands, "wire_bytes": total_wire, "png": str(out_png)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", default=None, help="Serial device path (auto-detect /dev/ttyACM*)")
    parser.add_argument("--wait-port", type=float, default=30.0, help="Seconds to wait for CDC port")
    parser.add_argument("--drain", type=float, default=2.0, help="Initial console drain seconds")
    parser.add_argument("--log", type=Path, help="Append console output to file")
    parser.add_argument("--frame2-out", type=Path, help="Capture FRM2 screen to PNG")
    parser.add_argument("--frame2-scale", type=int, choices=(1, 2), default=2)
    parser.add_argument("commands", nargs="*", help="I9CTL1 commands (e.g. ping status root-status threads)")
    args = parser.parse_args()

    deadline = time.monotonic() + args.wait_port
    port = None
    while time.monotonic() < deadline:
        port = find_cdc_port(args.port)
        if port and os.path.exists(port):
            break
        time.sleep(0.25)
    if not port:
        sys.exit("ERROR: No SC-03E USB CDC ACM port found (/dev/ttyACM*)")

    log_fp = args.log.open("a", encoding="utf-8") if args.log else None
    sess = CdcSession(port, log_file=log_fp)
    try:
        print(f"Connected to {port}", flush=True)
        for line in sess.drain(args.drain):
            print(line, flush=True)
        for cmd in args.commands:
            reply, payload = sess.command(cmd)
            print(f">>> {cmd}\n<<< {reply}", flush=True)
            if payload:
                print(payload.decode("utf-8", "replace"), flush=True)
        if args.frame2_out:
            meta = capture_frame2_png(sess, args.frame2_out, scale=args.frame2_scale)
            print(f"Captured FRM2 PNG: {meta}", flush=True)
    finally:
        sess.close()
        if log_fp:
            log_fp.close()


if __name__ == "__main__":
    main()

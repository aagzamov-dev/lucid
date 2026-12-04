#!/usr/bin/env python3
"""Show Lucid's rounded Cava bars in a Kitty terminal."""

import argparse
import base64
import fcntl
import json
import secrets
import signal
import struct
import subprocess
import sys
import termios
import time
import zlib
from functools import lru_cache
from pathlib import Path


CAVA_CONFIG = Path(__file__).resolve().with_name("quickshell.conf")
PALETTE = Path.home() / ".cache/quickshell/matugen.json"
FRAME_INTERVAL = 1 / 30


def accent():
    try:
        color = json.loads(PALETTE.read_text())["primary"]
        if isinstance(color, str) and color.startswith("#") and len(color) == 7:
            return bytes.fromhex(color[1:])
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return bytes.fromhex("a8c7fa")


def viewport(fd):
    rows, columns, pixels_w, pixels_h = struct.unpack(
        "HHHH", fcntl.ioctl(fd, termios.TIOCGWINSZ, bytes(8))
    )
    cell_w = max(1, pixels_w // columns) if pixels_w and columns else 8
    cell_h = max(1, pixels_h // rows) if pixels_h and rows else 16
    return max(1, columns) * cell_w, max(1, rows) * cell_h, cell_w, cell_h


@lru_cache(maxsize=512)
def rounded_rows(width, height, opacity):
    """Rasterize the two caps once per size and reuse the full-width middle."""
    radius = width / 2
    solid = bytes([opacity]) * width
    cap = []
    for y in range(width // 2):
        row = bytearray()
        for x in range(width):
            coverage = sum(
                (x + dx - radius) ** 2 + (y + dy - radius) ** 2 <= radius ** 2
                for dx in (0.25, 0.75) for dy in (0.25, 0.75)
            )
            row.append(round(opacity * coverage / 4))
        cap.append(bytes(row))
    return tuple(cap) + (solid,) * (height - 2 * len(cap)) + tuple(reversed(cap))


def png_chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def frame_png(width, height, slot, bar_width, bars, palette_chunks):
    # Each pixel stores opacity as a palette index. Filter bytes remain zero.
    stride = width + 1
    pixels = bytearray(stride * height)
    for index, (bar_height, opacity) in enumerate(bars):
        x = index * slot + (slot - bar_width) // 2
        y = (height - bar_height) // 2
        offset = y * stride + x + 1
        for row in rounded_rows(bar_width, bar_height, opacity):
            pixels[offset:offset + bar_width] = row
            offset += stride
    header = struct.pack(">IIBBBBB", width, height, 8, 3, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + png_chunk(b"IHDR", header) + palette_chunks
            + png_chunk(b"IDAT", zlib.compress(pixels, level=1)) + png_chunk(b"IEND", b""))


def kitty_image(png, image_id, left, top, cell_w, cell_h):
    column, x = divmod(left, cell_w)
    row, y = divmod(top, cell_h)
    packet = bytearray(f"\x1b[{row + 1};{column + 1}H".encode())
    controls = f"a=T,f=100,q=2,C=1,i={image_id},X={x},Y={y}"
    data = base64.b64encode(png)
    # Kitty limits each direct-transfer chunk to 4096 base64 bytes.
    for start in range(0, len(data), 4096):
        more = int(start + 4096 < len(data))
        header = f"{controls},m={more}" if controls else f"m={more}"
        packet.extend(f"\x1b_G{header};".encode())
        packet.extend(data[start:start + 4096])
        packet.extend(b"\x1b\\")
        controls = ""
    return packet


def delete_image(image_id):
    return f"\x1b_Ga=d,d=I,i={image_id},q=2;\x1b\\".encode()


def display(frames, output):
    image_id = secrets.randbelow(2**31 - 2) + 1
    previous_id = None
    previous_frame = None
    previous_slot = None
    levels = []
    palette = png_chunk(b"PLTE", accent() * 256) + png_chunk(b"tRNS", bytes(range(256)))
    try:
        output.write(b"\x1b[?1049h\x1b[?25l")
        output.flush()
        for line in frames:
            values = [min(100, max(0, int(value))) for value in line.split()]
            if not values:
                continue
            if len(values) == len(levels):
                # Match the gentle falloff of Lucid's media panel.
                levels = [max(value, old * 0.82 + value * 0.18) for old, value in zip(levels, values)]
            else:
                levels = values
            time_slot = int(time.monotonic() / FRAME_INTERVAL)
            if time_slot == previous_slot:
                continue
            previous_slot = time_slot

            term_w, term_h, cell_w, cell_h = viewport(output.fileno())
            available_width = min(640, term_w)
            height = min(96, term_h, max(24, term_h // 3))
            count = min(len(levels), max(1, available_width // 3))
            slot = available_width // count
            width = count * slot
            bar_width = min(8, max(1, slot // 2), height)
            bars = []
            for index in range(count):
                start = index * len(levels) // count
                end = (index + 1) * len(levels) // count
                level = max(levels[start:end]) / 100
                bar_height = max(bar_width, round(level * height))
                opacity = round(76 + 179 * min(1, level * 2))
                bars.append((bar_height, opacity))
            frame = ((term_w, term_h, cell_w, cell_h), width, height, slot, bar_width, bars)
            if frame == previous_frame:
                continue

            png = frame_png(width, height, slot, bar_width, bars, palette)
            packet = kitty_image(png, image_id, (term_w - width) // 2, (term_h - height) // 2, cell_w, cell_h)
            if previous_id is not None:
                packet.extend(delete_image(previous_id))
            output.write(packet)
            output.flush()
            previous_frame = frame
            previous_id, image_id = image_id, image_id + 1 if previous_id is None else previous_id
    finally:
        if previous_id is not None:
            output.write(delete_image(previous_id))
        output.write(b"\x1b[?1049l\x1b[?25h")
        output.flush()


def terminate(_signum, _frame):
    raise SystemExit(143)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    if not sys.stdout.isatty():
        parser.exit(1, "Open Kitty and run this command there.\n")

    signal.signal(signal.SIGTERM, terminate)
    try:
        with subprocess.Popen(["cava", "-p", str(CAVA_CONFIG)], stdout=subprocess.PIPE) as cava:
            try:
                display(cava.stdout, sys.stdout.buffer)
                return cava.wait()
            finally:
                if cava.poll() is None:
                    cava.terminate()
                    try:
                        cava.wait(timeout=1)
                    except subprocess.TimeoutExpired:
                        cava.kill()
    except KeyboardInterrupt:
        return 130
    except (OSError, ValueError) as error:
        parser.exit(1, f"Could not run the Cava visualizer: {error}\n")


if __name__ == "__main__":
    sys.exit(main())

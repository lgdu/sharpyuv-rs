#!/usr/bin/env python3
"""Prepare the 24 Kodak RGB images with the Python standard library.

Only handles this exact set of SHA-256 checked 8-bit, non-interlaced files.
No color conversions. The second digest covers all bytes fed to the worker.
"""
import csv
import hashlib
import os
from pathlib import Path
import struct
import subprocess
import zlib

ROOT = Path(__file__).resolve().parent.parent
URL = "https://r0k.us/graphics/kodak/kodak/"
MIRROR = ("https://raw.githubusercontent.com/MohamedBakrAli/"
          "Kodak-Lossless-True-Color-Image-Suite/"
          "dd2e1105fe8d9afe1120cd7e4c0e5e41f509a81b/PhotoCD_PCD0992/")
OUT = Path(os.environ.get("REF_DIR", ROOT / "target/reference"))


def ppm(png, w, h):
    if png[:8] != b"\x89PNG\r\n\x1a\n" or png[16:29] != struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0):
        raise ValueError("unexpected PNG format")
    pos = 8
    blocks = []
    while pos < len(png):
        size, kind = struct.unpack_from(">I4s", png, pos)
        if kind == b"IDAT":
            blocks.append(png[pos + 8:pos + size + 8])
        pos += size + 12
    raw = zlib.decompress(b"".join(blocks))
    pitch = 3 * w + 1
    if len(raw) != h * pitch:
        raise ValueError("wrong scanline length")
    result = bytearray(f"P6\n{w} {h}\n255\n", "ascii")
    prev = bytearray(3 * w + 3)
    for pos in range(0, len(raw), pitch):
        kind = raw[pos]
        row = bytearray(3) + raw[pos + 1:pos + pitch]
        for i in range(3, len(row)):
            a, b, c = row[i - 3], prev[i], prev[i - 3]
            if kind == 0:
                break
            if kind == 1:
                delta = a
            elif kind == 2:
                delta = b
            elif kind == 3:
                delta = (a + b) // 2
            elif kind == 4:
                # PNG Paeth prediction, including its tie-breaking order.
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                delta = a if pa <= pb and pa <= pc else b if pb <= pc else c
            else:
                raise ValueError("unexpected PNG row filter")
            row[i] = (row[i] + delta) & 255
        result.extend(row[3:])
        prev = row
    return result


def download(row, sources):
    name = row["name"]
    for base in list(sources):
        filename = (name if base == URL else name[-2:]) + ".png"
        result = subprocess.run(["curl", "--retry", "3", "--max-time", "60",
                                 "--max-filesize", "2000000", "-fsSL", base + filename],
                                stdout=subprocess.PIPE)
        if result.returncode or hashlib.sha256(result.stdout).hexdigest() != row["png_sha256"]:
            print(f"Could not verify {filename} from {base}")
            continue
        # Prefer a working source for the remaining images in this run.
        sources.remove(base)
        sources.insert(0, base)
        return result.stdout
    raise ValueError("no verified source available for " + name)


def prepare(row, sources):
    name = row["name"]
    path = OUT / (name + ".png")
    dest = path.with_suffix(".ppm")
    if dest.is_file() and hashlib.sha256(dest.read_bytes()).hexdigest() == row["ppm_sha256"]:
        return
    data = path.read_bytes() if path.exists() else download(row, sources)
    if hashlib.sha256(data).hexdigest() != row["png_sha256"]:
        raise ValueError("source checksum mismatch for " + name)
    decoded = ppm(data, int(row["width"]), int(row["height"]))
    if hashlib.sha256(decoded).hexdigest() != row["ppm_sha256"]:
        raise ValueError("pixel checksum mismatch for " + name)
    if not path.exists():
        path.write_bytes(data)
    dest.write_bytes(decoded)


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    sources = [URL, MIRROR]
    with (ROOT / "tools/kodak.csv").open() as f:
        for entry in csv.DictReader(f):
            prepare(entry, sources)
    print("Verified 24 Kodak RGB fixtures")

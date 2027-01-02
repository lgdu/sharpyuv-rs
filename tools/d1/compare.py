# SPDX-License-Identifier: BSD-3-Clause
"""Byte comparisons and deterministic, offline F0 controls for D1."""

from collections import Counter
import struct

# (name, width, height, row pitch in bytes, bytes per pixel or coefficient).
YUV_4X2 = (("Y", 4, 2, 4, 1), ("U", 2, 1, 2, 1), ("V", 2, 1, 2, 1))
RGBA_4X2 = (("RGBA", 4, 2, 16, 4),)


def location(data, offset, planes):
    if planes:
        for name, width, height, pitch, unit in planes:
            if offset < pitch * height:
                y, col = divmod(offset, pitch)
                x, component = divmod(col, unit)
                if x >= width:
                    return f" {name} padding(row={y},byte={col})"
                channel = "." + name[component] if name == "RGBA" else ""
                return f" {name}{channel}({x},{y})"
            offset -= pitch * height
    elif data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        start = 12
        while start + 8 <= len(data):
            length, = struct.unpack_from("<I", data, start + 4)
            end = start + 8 + length + (length & 1)
            if start <= offset < end:
                chunk = data[start:start + 4].decode("ascii", errors="replace")
                return f" RIFF {chunk} +{offset - start}"
            start = end
        return " RIFF"
    return ""


def equal(label: str, a: bytes, b: bytes, *, planes=()):
    """Require nonempty byte equality, with optional pixel location diagnostics."""
    if not a or not b:
        raise ValueError(f"{label}: empty output")
    if planes and len(a) != sum(h * pitch for _, _, h, pitch, _ in planes):
        raise ValueError(f"{label}: reference size disagrees with plane layout")
    if a == b:
        return
    offset = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
    where = location(a, offset, planes)
    got = b[offset:offset + 1].hex() or "EOF"
    want = a[offset:offset + 1].hex() or "EOF"
    raise ValueError(f"{label}: byte {offset}{where}, expected {want} got {got}, "
                     f"lengths {len(a)} and {len(b)}")


def requests(expected, observed):
    """Check every request identity, including duplicates that mask missing cases."""
    wanted, actual = Counter(expected), Counter(observed)
    if not wanted or any(n != 1 for n in wanted.values()):
        raise ValueError("invalid expected requests")
    if actual != wanted:
        raise ValueError(f"missing {sorted(wanted.keys() - actual.keys())}, "
                         f"duplicate {sorted(k for k, n in actual.items() if n > 1)}, "
                         f"unexpected {sorted(actual.keys() - wanted.keys())}")


def checks():
    """Exercise each rejection independently and check the reported location."""
    rejected = []

    def reject(name, operation, diagnostic):
        try:
            operation()
        except ValueError as exc:
            if diagnostic not in str(exc):
                raise ValueError(f"{name} failed for an unrelated reason: {exc}") from exc
            rejected.append(name)
        else:
            raise ValueError(f"comparison missed {name}")

    # 4x2 red/blue fixture. Upstream 1.6.0 direct YUV, and a separate
    # cwebp -lossless -exact stream with its decoded RGBA. Pad the alpha rows.
    yuv = bytes.fromhex("536532235365322328ffff47")
    rgba = bytes.fromhex("ff0000ff" * 2 + "0000ffff" * 2) * 2
    webp = bytes.fromhex("5249464622000000574542505650384c160000002f03400000"
                         "0f10f3bffff31f0e140208808226a2fff1")
    yuva = yuv + (b"\xff" * 4 + b"\xa5") * 2
    planes = YUV_4X2 + (("Alpha", 4, 2, 5, 1),)
    matrix = struct.pack("<12i", 16839, 33059, 6420, 1048576, -9719, -19081,
                         28800, 8388608, 28800, -24116, -4684, 8388608)
    for name, data, layout, offset, where in (
        ("Y", yuva, planes, 7, "Y(3,1)"),
        ("U", yuva, planes, 8, "U(0,0)"),
        ("V", yuva, planes, 11, "V(1,0)"),
        ("Alpha", yuva, planes, 19, "Alpha(2,1)"),
        ("padding", yuva, planes, 16, "Alpha padding(row=0,byte=4)"),
        ("matrix", matrix, (("matrix", 4, 3, 16, 4),), 20, "matrix(1,1)"),
        ("WebP", webp, (), 30, "RIFF VP8L +18"),
        ("RGBA", rgba, RGBA_4X2, 29, "RGBA.G(3,1)"),
    ):
        equal(name, data, data, planes=layout)
        damaged = bytearray(data)
        damaged[offset] ^= 1
        reject(name, lambda: equal(name, data, bytes(damaged), planes=layout),
               f"byte {offset} {where}")
    reject("empty", lambda: equal("WebP", b"", b""), "empty output")
    reject("short", lambda: equal("WebP", webp, webp[:-1]), "expected f1 got EOF")
    ids = ["first", "second"]
    requests(ids, ids)
    reject("missing", lambda: requests(ids, ["first"]), "missing ['second']")
    reject("duplicate", lambda: requests(ids, ids + ["second"]), "duplicate ['second']")
    return rejected

#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Stage already-linked x86-64 files at the original absolute paths of a VM root."""
import argparse
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import zlib

HERE = Path(__file__).resolve().parent
SHAPES = [(1, 1), (3, 17), (17, 3), (4, 4), (15, 1092), (16, 1024), (17, 964), (1024, 768)]


def png(width, height):
    def chunk(kind, data):
        return (struct.pack(">I", len(data)) + kind + data +
                struct.pack(">I", zlib.crc32(kind + data)))

    rows = bytearray()
    for y in range(height):
        rows.append(0)
        for x in range(width):
            rows.extend(((x*191 + y*13) & 255, (x ^ y) & 255, (x*3 - y*151) & 255))
    header = struct.pack(">2I5B", width, height, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(rows))
            + chunk(b"IEND", b""))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("parent", type=Path, help="trusted sealed static evidence tree")
    parser.add_argument("root", type=Path, help="Linux guest staging root")
    args = parser.parse_args()
    parent, root = args.parent.resolve(), args.root.resolve()
    sys.path.insert(0, str(parent/"tools/static"))
    import static_replay as replay
    from upstream import LIB, inventory, require, digest, write
    from review import read
    original = replay.compute(parent)
    replay.d1.match(read(parent/"report.json"), original)
    spec = read(parent/"spec.json")
    require(spec["cwd"] == "/workspace/m1-static" and
            read(parent/"d1/frozen/tools.json")["cwd"] == "/workspace/d1-smoke", "frozen paths")
    work = root/"workspace"
    d, s = work/"d1-smoke", work/"m1-static"
    work.mkdir()
    shutil.copyfile(HERE/"guest.py", work/"guest.py")
    subprocess.run(["cc", "-std=c11", "-Wall", "-Werror", "-O2", str(HERE/"avx2.c"),
                    "-o", root/"isa"], check=True)
    (work/"pictures").mkdir()
    for w, h in SHAPES:
        (work/"pictures"/f"{w}x{h}.png").write_bytes(png(w, h))
    for src, dst in ((parent/"tools", s/"tools"), (parent/"d1/dynamic/bin", d/"dynamic/bin")):
        shutil.copytree(src, dst)
    (d/"dynamic/lib").mkdir()
    for file in (parent/"d1/dynamic/lib").glob("*.so*"):
        shutil.copy2(file, d/"dynamic/lib"/file.name, follow_symlinks=False)
    for dst in (d/"upstream", s/"inputs"):
        dst.mkdir()
        for name in ("5x5.png", "4x2.png", "4x2.rgba", "5x5.rgba"):
            shutil.copyfile(parent/"d1/upstream"/name, dst/name)
    shutil.copy2(parent/"d1/upstream/client", d/"upstream/client")
    shutil.copyfile(parent/"d1/upstream"/LIB, work/"original")
    shutil.copyfile(parent/"d1/candidate/sdk/lib"/LIB, work/"rust")
    static = {}
    for stage in ("A", "B"):
        (work/stage).mkdir()
        for who in ("webp", "client"):
            folder = Path("links")/stage/who
            (s/folder).mkdir(parents=True)
            shutil.copy2(parent/folder/who, s/folder/who)
            shutil.copyfile(parent/folder/"link.map", work/stage/(who+".map"))
            static[stage+"/"+who] = read(parent/folder/"binding.json")
    # Direct client calibration is separate for each consumer and CPU.
    cases = [["F0", "client", c, ""] for c in replay.trace.cal.F0]
    hit = ["F0", "webp", "sharp", "residue"]
    main = [[phase, "webp", case, ""] for phase in ("F1", "F2") for case in ("sharp", "small")]
    direct = [[phase, "client", case, ""] for phase in ("F1", "F2") for case in ("direct", "options")]
    schedule = {key: (cases[:1] if key == "rollback" else cases) + [hit] + main + direct
                for key in replay.STAGES}
    dynamic = {stage: read(parent/"d1/runs"/stage/"binding.json") for stage in replay.STAGES}
    plan = dict(spec, static=static, dynamic=dynamic, schedule=schedule, isa=digest(root/"isa"),
                runner=digest(work/"guest.py"), parent=digest(parent/"report.json"),
                gdb=digest(root/"usr/bin/gdb"), extra=inventory(work/"pictures"),
                debugger=["/usr/bin/gdb", "-nx", "-batch", "-iex", "set auto-load off",
                          "-iex", "set debuginfod enabled off"])
    write(work/"plan.json", plan)


if __name__ == "__main__":
    main()

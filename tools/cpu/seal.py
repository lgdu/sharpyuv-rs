#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Seal two guest output tar streams and replay offline with the original M1 tools."""
import argparse
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("parent", type=Path)
    parser.add_argument("root", type=Path, help="same guest staging root used for both boots")
    parser.add_argument("out", type=Path)
    parser.add_argument("--ivy", type=Path, required=True)
    parser.add_argument("--haswell", type=Path, required=True)
    parser.add_argument("--machine", type=Path, required=True, help="VM launch and tool evidence directory")
    args = parser.parse_args()
    parent, work, root = args.parent.resolve(), args.out.resolve(), args.root.resolve()
    sys.path.insert(0, str(parent/"tools/d1"))
    from upstream import digest, inventory, require, write
    raw = work/"raw"
    work.mkdir(parents=True)
    raw.mkdir()
    for source in (*HERE.glob("*.py"), HERE/"avx2.c", root/"isa", root/"workspace/plan.json"):
        shutil.copyfile(source, raw/source.name)
    require(digest(HERE/"guest.py") == digest(root/"workspace/guest.py"), "guest runner changed")
    shutil.copytree(root/"workspace/pictures", raw/"pictures")
    shutil.copytree(args.machine, raw/"machine")
    write(raw/"staging.json", inventory(root))
    for name, image in (("IvyBridge", args.ivy), ("Haswell-noTSX", args.haswell)):
        with tarfile.open(image) as tar:
            files = tar.getmembers()
            require(len({m.name for m in files}) == len(files) and
                    all(m.isdir() or m.isfile() for m in files), "bad guest output tar")
            tar.extractall(raw/name, filter="data")
    for f in raw.rglob("*"):
        if f.is_file():
            f.chmod(0o444)
    write(work/"manifest.json", inventory(raw))
    write(work/"seal.json", dict(sha256=digest(work/"manifest.json")))
    command = [sys.executable, "-IB", str(raw/"replay_cpu.py"), str(parent), str(work)]
    for mode in (["--first"], ["--output", str(work/"replay.json")]):
        with tempfile.TemporaryDirectory() as empty:
            subprocess.run(command+mode, cwd=empty, env={"PATH": "/nonexistent", "LC_ALL": "C"},
                           check=True)
    require(digest(work/"report.json") == digest(work/"replay.json"), "replay digest mismatch")


if __name__ == "__main__":
    main()

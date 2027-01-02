#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Build the M1 AArch64 inputs on a cross host for smoke.py --prepared."""
import argparse
from pathlib import Path
import shutil
import subprocess

import package
import upstream
from upstream import digest, inventory, require, write


def freeze(work, linker, platform_record=None):
    # The runtime does not need a Rust toolchain, Git or a source checkout.
    # Preserve the host evidence separately from tools run inside the guest.
    upstream.check_source(work)
    record = work/"upstream"
    tools = {}
    for name in ("git", "rustc", "cargo", "cmake", "make", "tar", "ar", "nm", "readelf"):
        path = Path(shutil.which(name))
        tools[name] = dict(path=str(path), sha256=digest(path),
                           version=subprocess.check_output([path, "--version"], text=True).splitlines()[0])
    candidate = work/"candidate"
    b = package.build(candidate, False, linker)
    package.package(candidate, b, record/upstream.LIB, record/"libsharpyuv.a")
    old = package.verify(work/"baseline")
    require(old["baseline"] and old["commit"] == package.BASE and old["target"] == b["target"],
            "wrong baseline")
    if platform_record:
        shutil.copyfile(platform_record, record/"execution-environment.json")
    write(record/"cross.json", dict(prefix=str(work), commit=b["commit"], tools=tools,
          linker=str(linker), linker_sha256=digest(linker), sdk=digest(candidate/"sdk.tar.gz"),
          trees={k: inventory(work/k) for k in ("baseline", "candidate", "dynamic", "static")}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--toolchain", required=True, type=Path, help="CMake toolchain file")
    parser.add_argument("--cc", required=True, type=Path, help="AArch64 C compiler and Rust linker")
    parser.add_argument("--environment", type=Path, help="machine or emulator provenance")
    args = parser.parse_args()
    require(not package.run("git", "status", "--porcelain"), "dirty validation checkout")
    work, cc = args.out.resolve(), args.cc.resolve(strict=True)
    work.mkdir(parents=True)
    upstream.build(work, args.archive, args.toolchain.resolve(strict=True))
    upstream.client(work, str(cc))
    package.build(work/"baseline", True, cc)
    freeze(work, cc, args.environment)


if __name__ == "__main__":
    main()

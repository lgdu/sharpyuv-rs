#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Run the v0.7 §8.3 smoke test in a NEW private directory on Linux glibc x86-64 or AArch64."""
import argparse
import ctypes
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import zlib

import capture
import compare
import package
import replay
import review
import upstream
from upstream import LIB, digest, inventory, require, write

HERE = Path(__file__).resolve().parent


def freeze(work, prepared=None):
    frozen = work / "frozen"
    frozen.mkdir()
    for path in [*HERE.glob("*.py"), HERE/"client.c"]:
        shutil.copyfile(path, frozen/path.name)
        (frozen/path.name).chmod(0o444)
    programs = {}
    runtime = ("gdb", "cc", "ld", "nm", "readelf", "ar")
    builder = () if prepared else ("cmake", "make", "tar", "cargo", "rustc", "git")
    for name in runtime + builder:
        file = Path(shutil.which(name)).absolute()
        programs[name] = dict(path=str(file), sha256=digest(file),
                              version=subprocess.check_output([file, "--version"], text=True).splitlines()[0])
    programs["python"] = dict(path=sys.executable, sha256=digest(sys.executable),
                              version=sys.version, zlib=zlib.ZLIB_RUNTIME_VERSION)
    cpu = Path("/proc/cpuinfo").read_text().split("\n\n")[0]
    tools = dict(rules="v0.7-8.3-linux-2", prepared=prepared is not None, machine=platform.uname()._asdict(),
                 glibc=os.confstr("CS_GNU_LIBC_VERSION"), cpu=cpu, avx2="avx2" in cpu.split(),
                 programs=programs, files=inventory(frozen), upstream=inventory(work/"upstream"),
                 consumers=inventory(work/"dynamic"), tarball=upstream.SHA, cwd=str(work),
                 commit=prepared["commit"] if prepared else package.run("git", "rev-parse", "HEAD"),
                 schedule=replay.schedule(),
                 scope="D1 smoke only", env=capture.ENV)
    write(frozen/"tools.json", tools)
    return tools


def check_tools(work, tools):
    for name, spec in tools["programs"].items():
        require(digest(spec["path"]) == spec["sha256"], "changed program " + name)
    for name, (_, sha) in tools["files"].items():
        require(digest(HERE/name) == digest(work/"frozen"/name) == sha, "changed script " + name)
    require(tools["upstream"] == inventory(work/"upstream"), "changed input")


def install(work, source):
    # No process is running during a switch. Replace only the private DSO
    # and its two relative links. The retained upstream copy is off the RPATH.
    lib = work / "dynamic/lib"
    tmp = work / "incoming"
    shutil.copyfile(source, tmp)
    tmp.chmod(0o755)
    tmp.replace(lib/LIB)
    for name, target in package.LINKS.items():
        tmp.symlink_to(target)
        tmp.replace(lib/name)
    require(digest(source) == digest(lib/LIB), "installation mismatch")


def baseline(work, prepared=False):
    root = work / "baseline"
    if not prepared:
        package.build(root, True)
    old = root / "raw/libsharpyuv_c.so"
    lib = work / "dynamic/lib"
    # Reproduce the old SDK layout, then give exactly those same bytes
    # the required runtime name to separate loader and missing-export errors.
    try:
        (lib/package.SONAME).unlink()
        (lib/"libsharpyuv.so").unlink()
        shutil.copyfile(old, lib/"libsharpyuv.so")
        for label in ("unversioned", "versioned"):
            out = root/label
            out.mkdir()
            if label == "versioned":
                install(work, old)
            args = capture.argv(work, "sharp", out)
            result = subprocess.run(args, cwd=work, env=dict(capture.ENV, LD_DEBUG="libs"),
                                    capture_output=True)
            (out/"loader.log").write_bytes(result.stderr)
            write(out/"status.json", dict(exit=result.returncode, argv=args,
                                          library=digest(lib/"libsharpyuv.so")))
        replay.check_baseline(root)
    finally:
        install(work, work/"upstream"/LIB)


def decode(work):
    decoder = (work/"dynamic/lib/libwebpdecoder.so.3").resolve()
    lib = ctypes.CDLL(str(decoder))
    lib.WebPDecodeRGBAInto.argtypes = [ctypes.c_char_p, ctypes.c_size_t, ctypes.c_void_p,
                                       ctypes.c_size_t, ctypes.c_int]
    lib.WebPDecodeRGBAInto.restype = ctypes.c_void_p
    lib.WebPGetInfo.argtypes = [ctypes.c_char_p, ctypes.c_size_t,
                                ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int)]
    maps = Path("/proc/self/maps").read_text()
    deps = {line.split(None, 5)[-1] for line in maps.splitlines()
            if "r-xp" in line and " /" in line}
    require(str(decoder) in deps, "decoder identity")
    write(work/"runs/decoder.json", dict(decoder=str(decoder), version=lib.WebPGetDecoderVersion(),
          dependencies={path: digest(path) for path in sorted(deps)}, format="RGBA8 tightly packed"))
    for path in sorted((work/"runs").glob("*/*/webp")):
        data = path.read_bytes()
        w, h = ctypes.c_int(), ctypes.c_int()
        require(lib.WebPGetInfo(data, len(data), w, h) == 1, "WebPGetInfo")
        size = (4, 2) if "-small" in path.parent.name else (5, 5)
        require((w.value, h.value) == size, "decoded dimensions")
        buffer = ctypes.create_string_buffer(4*w.value*h.value)
        require(lib.WebPDecodeRGBAInto(data, len(data), buffer, len(buffer), 4*w.value),
                "WebPDecodeRGBAInto")
        path.with_name("rgba").write_bytes(buffer.raw)


def run_stage(work, stage, tools):
    check_tools(work, tools)
    print("Observing", stage, flush=True)
    bind = capture.binding(work, stage)
    root = work/"runs"/stage
    installed = inventory(work/"dynamic")
    expected = dict(tools["consumers"])
    if stage == "B":
        candidate = work/"candidate/sdk/lib"/LIB
        for name in [LIB, *package.LINKS]:
            expected["lib/" + name] = [candidate.stat().st_size, digest(candidate)]
    require(installed == expected, "unplanned installation change")
    write(root/"installed.json", installed)
    args = capture.argv(work, "version", root)
    result = subprocess.run(args, cwd=work, env=dict(capture.ENV, LD_BIND_NOW="1",
                             LD_DEBUG="bindings"), capture_output=True, check=True)
    (root/"immediate.log").write_bytes(result.stderr)
    write(root/"immediate.json", dict(argv=args, exit=result.returncode, out=result.stdout.decode()))
    for i, (phase, case, omit) in enumerate(tools["schedule"][stage]):
        print(stage, i, phase, case, omit, flush=True)
        out = capture.observe(work, bind, i, phase, case, omit)
        # Stop at the first untrustworthy observation, before issuing another request.
        review.inspect(out, bind, phase, case, omit, tools["avx2"])
    require(inventory(work/"dynamic") == installed, "installation changed while running")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--archive", type=Path, help="local pinned libwebp-1.6.0.tar.gz")
    parser.add_argument("--prepared", action="store_true", help="use a cross-built AArch64 tree")
    args = parser.parse_args()
    require(platform.system() == "Linux" and platform.machine() in ("x86_64", "aarch64") and
            os.confstr("CS_GNU_LIBC_VERSION").startswith("glibc "), "requires Linux x86-64 or AArch64 glibc")
    work = args.out.resolve()
    prepared = None
    if args.prepared:
        require(not args.archive and platform.machine() == "aarch64", "expected AArch64 guest")
        prepared = replay.prepared_inputs(work)
        upstream.check_source(work)
    else:
        require(not package.run("git", "status", "--porcelain"), "commit the intended candidate first")
        work.mkdir(parents=True)
        print("Building upstream once per configuration", flush=True)
        upstream.build(work, args.archive)
        upstream.client(work)
    tools = freeze(work, prepared)
    replay.platform_check(work, tools)
    compare.checks()
    run_stage(work, "calibration", tools)
    print("Checking the unmodified Rust baseline", flush=True)
    baseline(work, args.prepared)
    out = work/"candidate"
    if not args.prepared:
        print("Building isolated candidate", flush=True)
        build = package.build(out, False)
        require(build["commit"] == tools["commit"], "Rust checkout changed")
        package.package(out, build, work/"upstream"/LIB, work/"upstream/libsharpyuv.a")
    record = package.verify(out)
    write(work/"frozen/selection.json", dict(build_id=record["build_id"],
          archive=record["sha256"], tools=digest(work/"frozen/tools.json"),
          original=digest(work/"upstream"/LIB), candidate=digest(out/"sdk/lib"/LIB)))
    run_stage(work, "A", tools)
    try:
        install(work, out/"sdk/lib"/LIB)
        run_stage(work, "B", tools)
    finally:
        install(work, work/"upstream"/LIB)
    run_stage(work, "rollback", tools)
    upstream.check_source(work)
    check_tools(work, tools)
    decode(work)
    replay.seal(work)
    write(work/"report.json", replay.compute(work))
    with tempfile.TemporaryDirectory(dir=work) as empty:
        subprocess.run([sys.executable, "-B", work/"frozen/replay.py", work,
                        "--output", work/"replay.json"], cwd=empty,
                       env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"}, check=True)
    print("D1 smoke and replay complete:", work/"report.json")


if __name__ == "__main__":
    main()

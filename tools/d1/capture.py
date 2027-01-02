# SPDX-License-Identifier: BSD-3-Clause
"""Per-process binding of GDB breakpoints to the current ELF files."""
import shutil
import os
from pathlib import Path
import struct
import subprocess

import calibration
from upstream import LIB, digest, require, write

HERE = Path(__file__).resolve().parent
KERNELS = {"SharpYuvUpdateY_NEON": "NEON", "sharpyuv::kernels::neon::luma": "NEON",
           "SharpYuvUpdateY_SSE2": "SSE2", "SharpYuvUpdateY_C": "C",
           "sharpyuv::kernels::luma_scalar": "Scalar",
           "sharpyuv::kernels::avx2::luma": "AVX2"}
API = ("SharpYuvGetVersion", "SharpYuvInit", "SharpYuvGetConversionMatrix",
       "SharpYuvConvert", "SharpYuvConvertWithOptions", "SharpYuvOptionsInitInternal",
       "SharpYuvComputeConversionMatrix")
ENV = {"PATH": "/usr/bin:/bin", "LC_ALL": "C", "SHELL": "/bin/sh"}
CASES = ("sharp", "small", "noasm", "off", "version", "direct", "options")


def machine(path):
    with path.open("rb") as f:
        head = f.read(20)
    arch = {62: "x86_64", 183: "aarch64"}.get(int.from_bytes(head[18:20], "little"))
    require(head[:6] == b"\x7fELF\x02\x01" and arch, "unsupported ELF64 architecture")
    return arch


def expected_kernel(arm, rust, policy, avx2):
    # In the default Linux AArch64 CMake build NEON is mandatory. Verify
    # the absence of the C kernel independently in parse_symbols.
    if arm:
        return "NEON"
    wide = policy in ("wide", "disabled")
    if rust:
        return "AVX2" if avx2 and not wide and policy != "sse2" else "Scalar"
    return "C" if wide else "SSE2"


def elf_offsets(path):
    data = path.read_bytes()
    machine(path)
    start, = struct.unpack_from("<Q", data, 32)
    size, count = struct.unpack_from("<HH", data, 54)
    for i in range(count):
        typ, flags, offset, vaddr, _, length = struct.unpack_from("<IIQQQQ", data, start + i*size)
        if typ == 1 and flags & 1:
            yield offset, vaddr, length


def symbols(path, webp=False):
    raw = subprocess.check_output(["nm", "-nC", "--defined-only", path], text=True)
    return parse_symbols(path, raw, webp), raw


def parse_symbols(path, raw, webp):
    names = {}
    for line in raw.splitlines():
        fields = line.split(None, 2)
        if len(fields) == 3 and fields[2] in (*API, *KERNELS, "WebPEncode", "SharpYuvGetCPUInfo"):
            require(fields[2] not in names, "ambiguous symbol")
            names[fields[2]] = int(fields[0], 16)
    wanted = ["WebPEncode"] if webp else [*API, *(k for k in KERNELS if k in names)]
    if not webp:
        found = {k for k in KERNELS if k in names}
        if machine(path) == "aarch64":
            require(found in ({"SharpYuvUpdateY_NEON"}, {"sharpyuv::kernels::neon::luma"},
                              {"sharpyuv::kernels::neon::luma", "sharpyuv::kernels::luma_scalar"}),
                    f"expected mandatory NEON kernels, got {found}")
        else:
            require(found in ({"SharpYuvUpdateY_C", "SharpYuvUpdateY_SSE2"},
                              {"sharpyuv::kernels::avx2::luma", "sharpyuv::kernels::luma_scalar"}),
                    "missing x86 kernel symbols")
    result = []
    for name in wanted:
        va = names[name]
        off, = [o + va - v for o, v, size in elf_offsets(path) if v <= va < v + size]
        item = dict(fn=name, offset=off, va=va, path=str(path))
        if name == "SharpYuvInit" and "SharpYuvGetCPUInfo" in names:
            item["special"] = names["SharpYuvGetCPUInfo"] - va
        result.append(item)
    return result


def identity(path):
    s = path.stat()
    return dict(sha256=digest(path), path=str(path), dev=[os.major(s.st_dev), os.minor(s.st_dev)],
                inode=s.st_ino)


def binding(work, stage):
    lib = (work / "dynamic/lib" / LIB).resolve()
    webp = (work / "dynamic/lib/libwebp.so.7").resolve()
    cwebp = work / "dynamic/bin/cwebp"
    client = work / "upstream/client"
    directory = work / "runs" / stage
    directory.mkdir(parents=True)
    sharp, raw = symbols(lib)
    (directory/"sharp.nm").write_text(raw)
    encode, raw = symbols(webp, True)
    (directory/"webp.nm").write_text(raw)
    record = dict(sharp=sharp, encode=encode, stage=stage,
                  files={key: identity(p) for key, p in
                         zip(("lib", "webp", "cwebp", "client"), (lib, webp, cwebp, client))})
    write(directory/"binding.json", record)
    return record


def argv(work, case, output):
    image = work / "upstream"
    if case in calibration.MODES:
        return [str(image/"client"), case, str(image/"4x2.rgba"), str(output/"planes")]
    exe = str(work/"dynamic/bin/cwebp")
    if case == "version":
        return [exe, "-version"]
    require(case in CASES, "unknown cwebp case")
    return [exe, "-quiet", "-q", "75", "-m", "4",
            *([] if case == "off" else ["-sharp_yuv"]),
            *(["-noasm"] if case == "noasm" else []),
            str(image/("4x2.png" if case == "small" else "5x5.png")), "-o", str(output/"webp")]


def run_name(number, phase, case, omit):
    return f"{number:02}-{phase}-{case}" + ("-" + omit if omit else "")


def observe(work, bind, number, phase, case, omit=""):
    name = run_name(number, phase, case, omit)
    out = work / "runs" / bind["stage"] / name
    out.mkdir()
    keys = ("client", "lib") if case in calibration.MODES else ("cwebp", "lib", "webp")
    for key in keys:
        file = bind["files"][key]
        require(identity(Path(file["path"])) == file, "target changed before exec")
    syms = bind["sharp"] + ([] if "client" in keys else bind["encode"])
    args = argv(work, case, out)
    request = dict(id=bind["stage"] + "/" + name, case=case, phase=phase, omit=omit,
                   symbols=syms, kernels=list(KERNELS), argv=args, cwd=str(work),
                   binding=digest(out.parent/"binding.json"))
    write(out/"request.json", request)
    env = dict(ENV)
    if os.getenv("LD_LIBRARY_PATH"):
        env["LD_LIBRARY_PATH"] = os.environ["LD_LIBRARY_PATH"]  # GDB only
    cmd = [shutil.which("gdb"), "-nx", "-batch", "-iex", "set auto-load off",
           "-iex", "set debuginfod enabled off"]
    if os.getenv("GDB_DATA_DIRECTORY"):
        cmd += ["--data-directory=" + os.environ["GDB_DATA_DIRECTORY"]]
    cmd += ["-ex", f"python out = {str(out)!r}", "-x", str(HERE/"observe.py"), args[0]]
    with (out/"gdb.log").open("x") as f:
        result = subprocess.run(cmd, env=env, cwd=work, stdout=f, stderr=f, timeout=360)
    if result.returncode or not (out/"trace.json").exists():
        raise RuntimeError(f"Observation unavailable in {out}:\n" + (out/"gdb.log").read_text()[-1500:])
    return out

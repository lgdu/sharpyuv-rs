#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""M1 Linux static smoke. Requires an existing sealed D1 evidence tree."""
import argparse
import ctypes
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent/"d1")]

import capture
import compare
import replay as d1
import s_link as link
import s_trace as trace
from review import read, reject
from upstream import digest, inventory, require, write


def programs():
    result = {}
    for name in ("cc", "ld", "nm", "ar", "readelf", "gdb", "python"):
        path = Path(sys.executable if name == "python" else
                    shutil.which(name, path=None if name == "gdb" else link.ENV["PATH"]))
        version = subprocess.check_output([path, "--version"], text=True).splitlines()[0]
        result[name] = dict(path=str(path), sha256=digest(path), version=version)
    return result


def prepare(parent, work):
    tools = programs()
    prior = work/"d1"
    prior.mkdir()
    for name in d1.EVIDENCE:
        shutil.copytree(parent/name, prior/name, symlinks=True)
    for name in ("manifest.json", "seal.json", "report.json", "replay.json"):
        shutil.copy2(parent/name, prior/name)
    # Check the archived original and SDK against their external build record,
    # independently of the working tree or any development target directory.
    previous = d1.compute(prior)
    require(previous["machine"] == platform.machine(), "cross-machine static inputs")
    d1.match(read(prior/"report.json"), previous)
    d1.match(read(prior/"replay.json"), previous)
    inputs, cwd = work/"inputs", work/"link"
    for path in (inputs, cwd, work/"controls", work/"tools/d1", work/"tools/static"):
        path.mkdir(parents=True)
    for src in (HERE, HERE.parent/"d1"):
        for file in src.iterdir():
            if file.suffix in (".py", ".c"):
                copy = work/"tools"/src.name/file.name
                shutil.copyfile(file, copy)
                copy.chmod(0o444)
    for name in ("5x5.rgba", "4x2.rgba"):
        shutil.copy2(prior/"upstream"/name, inputs/name)
    alpha = bytearray((inputs/"5x5.rgba").read_bytes())
    alpha[3::4] = bytes((i*255)//24 for i in range(25))
    (inputs/"alpha.rgba").write_bytes(alpha)
    shutil.copy2(prior/"static/lib"/link.WEBP, cwd/link.WEBP)
    shutil.copy2(prior/"upstream/client.o", cwd/"client.o")
    link.run(cwd, link.COMPILE, inputs/"compile")
    for who in link.CLIENTS:
        (cwd/(who+".o")).chmod(0o444)
        link.run(cwd, ["nm", "-P", who+".o"], inputs/who)
    link.record_archive(work, "webp", link.WEBP)
    for label, file in (("A", prior/"static/lib"/link.SHARP),
                        ("B", prior/"candidate/sdk/lib"/link.SHARP)):
        link.replace(work, file)
        link.record_archive(work, label, link.SHARP)
    link.replace(work, prior/"static/lib"/link.SHARP)
    webp, supplies, analysis = link.check_inputs(work)
    write(inputs/"archive-comparison.json", analysis)
    cpu = Path("/proc/cpuinfo").read_text().split("\n\n")[0]
    spec = dict(scope="M1 Linux " + platform.machine() + " static smoke", cwd=str(work), env=link.ENV,
                source=digest(prior/"manifest.json"), sdk=previous["selection"]["archive"],
                build_id=previous["selection"]["build_id"], candidate=previous["commit"],
                scripts=inventory(work/"tools"), programs=tools, cpu=cpu, avx2="avx2" in cpu.split(),
                debugger=trace.debugger(), rules="v0.7-M1-S/2",
                machine=platform.uname()._asdict(), glibc=os.confstr("CS_GNU_LIBC_VERSION"),
                webp=digest(cwd/link.WEBP), objects={k: digest(cwd/(k+".o")) for k in link.CLIENTS},
                providers={k: read(inputs/k/"archive.json")["sha256"] for k in ("A", "B")},
                commands={k: link.command(k) for k in link.CLIENTS}, response_files=[],
                pictures={p.name: digest(p) for p in inputs.glob("*.rgba")},
                schedule={k: trace.schedule(k) for k in ("A", "B", "rollback")},
                expected=trace.WEBP_CASES, inputs=inventory(inputs))
    write(work/"spec.json", spec)
    return spec, webp, supplies


def observe(work, spec, stage, targets):
    print("Calibrating and verifying", stage, flush=True)
    for number, item in enumerate(spec["schedule"][stage]):
        phase, who, mode, omit = item
        binding, spans, _ = targets[who]
        req = trace.request(spec, binding, stage, number, item)
        print(req["id"], flush=True)
        out = trace.collect(work, req)
        result = trace.inspect(out, req, binding, spans, spec["avx2"])
        if mode == "sharp" and phase == "F1":
            print(stage, result["kernels"], result["output"], flush=True)


def negatives(work, spec, targets):
    # Run the same path twice in an isolated directory. The stale B link
    # record must fail even when the substituted A produces identical WebP.
    folder = work/"controls"
    for who in link.CLIENTS:
        program = bytearray((work/"links/B"/who/who).read_bytes())
        program[-1] ^= 1
        (folder/(who+".damaged")).write_bytes(program)
    path = folder/"webp"
    active = targets["B"]["webp"][0]
    for i, (stage, phase) in enumerate((("B", "F1"), ("A", "F2"))):
        shutil.copyfile(work/"links"/stage/"webp/webp", folder/"copy")
        (folder/"copy").chmod(0o555)
        (folder/"copy").replace(path)
        shadow = dict(active, exe=capture.identity(path),
                      symbols=[dict(s, path=str(path)) for s in active["symbols"]])
        req = trace.request(spec, shadow, "mismatch", i, [phase, "webp", "sharp", ""])
        out = trace.collect(work, req)
        if i == 0:
            trace.inspect(out, req, shadow, targets["B"]["webp"][1], spec["avx2"])
            write(folder/"expected.json", shadow)
        else:
            reject("wrong process image", trace.identity, read(out/"trace.json"),
                   read(folder/"expected.json"))

    link.replace(work, None)
    link.link(work, "missing", "webp", "missing")
    link.replace(work, work/"controls/withdrawn.a")
    link.link(work, "omitted", "webp", "omit")
    link.replace(work, work/"d1/static/lib"/link.SHARP)
    wrong = link.link(work, "wrong", "webp")
    link.run(work, [str(wrong/"webp"), "sharp", str(work/"inputs/5x5.rgba"),
                    str(folder/"wrong.webp")], folder/"wrong")


def decode(work):
    path = (work/"d1/dynamic/lib/libwebpdecoder.so.3").resolve()
    lib = ctypes.CDLL(str(path))
    lib.WebPDecodeRGBAInto.argtypes = [ctypes.c_char_p, ctypes.c_size_t, ctypes.c_void_p,
                                       ctypes.c_size_t, ctypes.c_int]
    lib.WebPDecodeRGBAInto.restype = ctypes.c_void_p
    lib.WebPGetInfo.argtypes = [ctypes.c_char_p, ctypes.c_size_t,
                                ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int)]
    maps = Path("/proc/self/maps").read_text()
    deps = {line.split(None, 5)[-1] for line in maps.splitlines() if "r-xp" in line and " /" in line}
    require(str(path) in deps, "decoder mapping")
    write(work/"inputs-decoder.json", dict(path=str(path), sha256=digest(path),
          version=lib.WebPGetDecoderVersion(), dependencies={p: digest(p) for p in sorted(deps)},
          format="RGBA8", stride="4*width"))
    for file in sorted((work/"runs").glob("*/*/webp")):
        data = file.read_bytes()
        w, h = ctypes.c_int(), ctypes.c_int()
        require(lib.WebPGetInfo(data, len(data), w, h) == 1, "decoder input")
        require((w.value, h.value) == ((4, 2) if "-small" in file.parent.name else (5, 5)),
                "decoder dimensions")
        rgba = ctypes.create_string_buffer(4*w.value*h.value)
        require(lib.WebPDecodeRGBAInto(data, len(data), rgba, len(rgba), 4*w.value), "decode")
        file.with_name("rgba").write_bytes(rgba.raw)


def main():
    import static_replay
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("d1", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    require(platform.machine() in ("x86_64", "aarch64") and platform.system() == "Linux" and
            os.confstr("CS_GNU_LIBC_VERSION").startswith("glibc "), "Linux glibc x86-64 or AArch64 required")
    work = args.out.resolve()
    work.mkdir(parents=True)
    spec, webp, supplies = prepare(args.d1.resolve(), work)
    compare.checks()
    targets = {}
    for stage in ("A", "B"):
        if stage == "B":
            link.replace(work, work/"d1/candidate/sdk/lib"/link.SHARP)
        targets[stage] = {}
        for who in link.CLIENTS:
            folder = link.link(work, stage, who)
            verified = link.verify(work, spec, stage, who, webp | supplies[stage])
            write(folder/"binding.json", verified[0])
            targets[stage][who] = verified
        observe(work, spec, stage, targets[stage])
    negatives(work, spec, targets)
    # Reuse the saved executable and map. There is no rollback relink.
    observe(work, spec, "rollback", targets["A"])
    decode(work)
    require(programs() == spec["programs"] and inventory(work/"tools") == spec["scripts"],
            "tool changed")
    static_replay.seal(work)
    write(work/"report.json", static_replay.compute(work))
    with tempfile.TemporaryDirectory() as empty:
        subprocess.run([sys.executable, "-IB", work/"tools/static/static_replay.py", work,
                        "--output", work/"replay.json", "--receipt", work/"replay-check.json"],
                       cwd=empty, env=link.ENV, check=True)


if __name__ == "__main__":
    main()

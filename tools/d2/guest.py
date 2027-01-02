#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Run only inside the isolated Linux observer VM."""
import ctypes
import os
from pathlib import Path
import shutil
import subprocess
import sys
from time import monotonic_ns as clock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (STAGES, EXTRA, LIB, LINKS, capture, d1, digest, gdb_command, read,
                    request, require, review, tree)
from upstream import write

OUT = Path("/results")
ROOT = Path("/target")
NEG = Path("/negative")
PLAN = read(Path("/plan.json"))
CWD = Path(PLAN["cwd"])
AVX = PLAN["model"] == "Haswell-noTSX"


def path(root, name):
    return root / str(name).lstrip("/")


def withdraw(root):
    directory = path(root, CWD/"dynamic/lib")
    for name in LINKS:
        (directory/name).unlink()
    (directory/LIB).unlink()


def install(root, source):
    directory = path(root, CWD/"dynamic/lib")
    require(not any((directory/name).exists() or (directory/name).is_symlink() for name in (LIB, *LINKS)),
            "provider still present")
    shutil.copyfile(source, directory/LIB)
    for name, link in LINKS.items():
        (directory/name).symlink_to(link)


def identities(root):
    result = {}
    for name, v in PLAN["binding"]["A"]["files"].items():
        file = path(root, v["path"])
        result[name] = dict(capture.identity(file), path=v["path"])
    return result


def snapshot(root, stage, key):
    t = tree(root)
    require(t == read(Path("/expected.json"))[stage], "unexpected runtime tree " + stage)
    write(OUT/stage/(key+".json"), dict(ns=clock(), tree=t))


def plain(root, folder, mode):
    """Also prove startup without GDB and record the eager-binding diagnostic separately."""
    env = dict(s.split("=", 1) for s in PLAN["env"])
    args = capture.argv(CWD, "version" if mode == "immediate" else "sharp", CWD)
    if mode == "immediate":
        env.update(LD_BIND_NOW="1", LD_DEBUG="bindings")
    webp = path(root, CWD/"webp")
    require(not webp.exists(), "previous output")

    def enter():
        os.chroot(root)
        os.chdir(CWD)

    start = clock()
    proc = subprocess.Popen(args, preexec_fn=enter, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    stdout, stderr = proc.communicate()
    write(folder/(mode+".json"), dict(argv=args, cwd=str(CWD), env=env, root=str(root),
          pid=proc.pid, start=start, finish=clock(), exit=proc.returncode))
    (folder/(mode+".stdout")).write_bytes(stdout)
    (folder/(mode+".stderr")).write_bytes(stderr)
    if mode == "missing":
        require(proc.returncode == 127 and b"libsharpyuv.so.0: cannot open shared object file" in stderr
                and not webp.exists(), "wrong missing-library failure")
    else:
        require(proc.returncode == 0, "startup failed " + str(stderr[-300:]))
        if mode == "plain":
            webp.rename(folder/"plain.webp")


def observe(root, stage, binding, i, item):
    req = request(PLAN, binding, i, item, str(root))
    folder = OUT/req["id"]
    folder.mkdir()
    dest = path(root, CWD/"runs"/req["id"])
    dest.mkdir(parents=True)
    write(folder/"request.json", dict(req, binding=digest(folder.parent/"binding.json")))
    args = gdb_command(str(root), folder, req["argv"][0])
    print(req["id"], flush=True)
    start = clock()
    with (folder/"gdb.log").open("x") as log:
        p = subprocess.run(args, cwd="/", env=capture.ENV, stdout=log, stderr=log, timeout=420)
    write(folder/"session.json", dict(start=start, finish=clock(), command=args, status=p.returncode,
          gdb=digest(args[0]), env=capture.ENV))
    if p.returncode or not (folder/"trace.json").exists():
        raise RuntimeError((folder/"gdb.log").read_text()[-1600:] + (folder/"stderr").read_text()[-600:])
    for f in dest.iterdir():
        require(f.name in ("webp", "planes"), "unexpected request output")
        f.rename(folder/f.name)
    dest.rmdir()
    trace = read(folder/"trace.json")
    require(trace["env"] == PLAN["env"] and trace["backend"] == PLAN["debugger"], "environment")
    if stage in ("fallback", "wrong"):
        review.lifecycle(trace, "F2")
        review.reject("identity lib", review.identity, trace, binding, False)
        require(trace["exit"] == 0 and digest(folder/"webp") == digest(OUT/"A/plain.webp"), "wrong library")
    else:
        review.inspect(folder, binding, *item, AVX)
    write(folder/"output.json", dict(id=req["id"], session=trace["session"], pid=trace["pid"],
          ticks=trace["ticks"], request=digest(folder/"request.json"), trace=digest(folder/"trace.json"),
          payload=digest(folder/PLAN["targets"][req["id"]]["payload"])))


def run(root, stage, expected=None):
    folder = OUT/stage
    folder.mkdir()
    snapshot(root, stage, "before")
    binding = dict(PLAN["binding"][stage if stage in STAGES else "B"], stage=stage)
    binding["files"] = identities(root) if not expected else expected
    for k, f in binding["files"].items():
        require(f["sha256"] == PLAN["binding"][stage if stage in STAGES else "B"]["files"][k]["sha256"],
                "binding identity " + k)
    write(folder/"binding.json", binding)
    if stage in STAGES:
        plain(root, folder, "immediate")
        plain(root, folder, "plain")
        require(digest(folder/"plain.webp") == digest(OUT/"calibration/plain.webp"), "standalone encode")
    for i, item in enumerate(PLAN["schedule"][stage]):
        observe(root, stage, binding, i, item)
    snapshot(root, stage, "after")


def supplemental(stage):
    # Separate cold processes, outside every formal trace and output interval.
    base=OUT/stage
    cwd=path(ROOT,CWD)
    def enter():
        os.chroot(ROOT)
        os.chdir(CWD)
    env=dict(s.split("=",1) for s in PLAN["env"])
    for pic in sorted(Path("/pictures").glob("*.png")):
        require(not (cwd/pic.name).exists() and not (cwd/"extra.webp").exists(),"extra files")
        shutil.copyfile(pic,cwd/pic.name)
        cmd=[str(CWD/"dynamic/bin/cwebp"),"-quiet","-q","75","-m","4","-sharp_yuv",
             str(CWD/pic.name),"-o",str(CWD/"extra.webp")]
        begin=clock()
        proc=subprocess.Popen(cmd,env=env,preexec_fn=enter,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        out,err=proc.communicate()
        require(not proc.returncode and not out and not err,"supplemental encode")
        write(base/(pic.stem+".json"),dict(pid=proc.pid,start=begin,end=clock(),status=proc.returncode,
              argv=cmd,env=env,source=digest(cwd/pic.name),output=digest(cwd/"extra.webp"),files=identities(ROOT)))
        (cwd/pic.name).unlink()
        (cwd/"extra.webp").rename(base/(pic.stem+".webp"))
    require(tree(ROOT)==read(Path("/expected.json"))[stage],"cold launch altered install")


def controls():
    # Only operate on a disposable copy, after the clean A/B/A run has completed.
    shutil.copytree(ROOT, NEG, symlinks=True)
    withdraw(NEG)
    (OUT/"missing").mkdir()
    snapshot(NEG, "missing", "before")
    plain(NEG, OUT/"missing", "missing")
    snapshot(NEG, "missing", "after")
    install(NEG, "/candidate")
    system = NEG/"usr/lib"/(PLAN["arch"]+"-linux-gnu")
    shutil.copyfile("/original", system/LIB)
    (system/"libsharpyuv.so.0").symlink_to(LIB)
    run(NEG, "coexist")
    expected = identities(NEG)
    withdraw(NEG)
    run(NEG, "fallback", expected)
    (system/"libsharpyuv.so.0").unlink()
    (system/LIB).unlink()
    install(NEG, "/original")
    run(NEG, "wrong", expected)


def decode():
    name = "/decoder"
    lib = ctypes.CDLL(name)
    lib.WebPGetInfo.argtypes = [ctypes.c_char_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_int),
                                ctypes.POINTER(ctypes.c_int)]
    lib.WebPDecodeRGBAInto.argtypes = [ctypes.c_char_p, ctypes.c_size_t, ctypes.c_void_p,
                                       ctypes.c_size_t, ctypes.c_int]
    lib.WebPDecodeRGBAInto.restype = ctypes.c_void_p
    maps = Path("/proc/self/maps").read_text()
    deps = {line.split(None, 5)[-1] for line in maps.splitlines() if "r-xp" in line and " /" in line}
    require(name in deps and lib.WebPGetDecoderVersion() == 0x010600, "decoder identity")
    (OUT/"decoder.maps").write_text(maps)
    write(OUT/"decoder.json", dict(decoder=name, version=lib.WebPGetDecoderVersion(),
          dependencies={p: digest(p) for p in sorted(deps)}, format="RGBA8 tightly packed"))
    for file in [*sorted(OUT.glob("*/*/webp")), *sorted(OUT.glob("*/plain.webp"))]:
        data = file.read_bytes()
        w, h = ctypes.c_int(), ctypes.c_int()
        require(lib.WebPGetInfo(data, len(data), w, h) == 1, "invalid WebP")
        require((w.value, h.value) == ((4, 2) if "-small" in file.parent.name else (5, 5)), "dimensions")
        rgba = ctypes.create_string_buffer(4*w.value*h.value)
        require(lib.WebPDecodeRGBAInto(data, len(data), rgba, len(rgba), 4*w.value), "decode")
        file.with_suffix(".rgba" if file.suffix else ".raw").write_bytes(rgba.raw)


def main():
    require(os.uname().machine == PLAN["arch"], "wrong guest")
    OUT.mkdir()
    cpu = Path("/proc/cpuinfo").read_text()
    (OUT/"cpuinfo").write_text(cpu)
    require(("avx2" in cpu.split()) == AVX and
            (PLAN["arch"] != "aarch64" or "asimd" in cpu.split()), "CPU features")
    require(tree(Path("/tools")) == read(Path("/scripts.json")), "observer changed")
    write(OUT/"start.json", dict(ns=clock(), python=sys.version, kernel=list(os.uname()),
          glibc=os.confstr("CS_GNU_LIBC_VERSION"), boot=Path("/proc/sys/kernel/random/boot_id").read_text(),
          cmdline=Path("/proc/cmdline").read_text(), plan=digest("/plan.json"), scripts=digest("/scripts.json"),
          tools={p: digest(p) for p in ("/usr/bin/python3", "/usr/bin/gdb", "/decoder", "/candidate")}))
    if "grade" in PLAN and PLAN["arch"]=="x86_64":
        (OUT/"isa.json").write_bytes(subprocess.check_output(["/isa"]))
    d1.compare.checks()
    shutil.copyfile(path(ROOT, CWD/"dynamic/lib"/LIB), "/original")
    for stage in STAGES:
        if stage in ("B", "rollback"):
            withdraw(ROOT)
            install(ROOT, "/candidate" if stage == "B" else "/original")
        run(ROOT, stage)
        if stage!="calibration" and (OUT/"isa.json").exists():
            supplemental(stage)
    controls()
    decode()
    write(OUT/"finish.json", dict(ns=clock(), target=tree(ROOT), scripts=tree(Path("/tools"))))


if __name__ == "__main__":
    main()

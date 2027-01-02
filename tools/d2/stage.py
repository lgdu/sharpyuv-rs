#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Build a Linux observer initramfs and an allowlisted runtime root from M1 evidence."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (MODELS, LIB, LINKS, HERE, digest, plan_for, read, require, runtime, tree)
from upstream import write


def copy(source, dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, dest)
    dest.chmod(0o755 if os.access(source, os.X_OK) else 0o644)


def observer(source, root, arch):
    for name in ("dev", "proc", "sys", "tmp", "root", "etc", "usr/bin", "usr/lib"):
        (root/name).mkdir(parents=True, exist_ok=True)
    for name in ("bin", "lib"):
        (root/name).symlink_to("usr/"+name)
    for name in ("gdb", "python3", "busybox"):
        copy(source/"usr/bin"/name, root/"usr/bin"/name)
    (root/"usr/bin/sh").symlink_to("busybox")
    for name in ("usr/lib/python3.13", "usr/share/gdb/python", "usr/share/gdb/syscalls"):
        shutil.copytree(source/name, root/name, symlinks=True,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "config-3.13-*"))
    directory = Path("usr/lib")/(arch+"-linux-gnu")
    for path in (source/directory).glob("*.so.*"):
        if path.is_file() and not path.name.startswith(("libwebp", "libsharpyuv")):
            copy(path, root/directory/path.name)
    if arch == "x86_64":
        copy(source/"lib64/ld-linux-x86-64.so.2", root/"lib64/ld-linux-x86-64.so.2")
    else:
        (root/"usr/lib/ld-linux-aarch64.so.1").symlink_to("aarch64-linux-gnu/ld-linux-aarch64.so.1")
    copy(source/"blk.ko", root/"blk.ko")
    copy(HERE/"init", root/"init")
    (root/"init").chmod(0o755)


def stage(parent, source, work, model, grade="D2"):
    from common import executable
    root, raw = work/"initrd", work/"raw"
    root.mkdir(parents=True)
    raw.mkdir()
    plan = plan_for(parent, model, grade)
    arch, cwd = plan["arch"], plan["cwd"]
    observer(source, root, arch)
    for script in (HERE.parent/"d1").glob("*.py"):
        copy(script, root/"tools/d1"/script.name)
    for name in ("common.py", "enter.py", "guest.py", "stage.py", "init"):
        copy(HERE/name, root/"tools/d2"/name)
    write(root/"scripts.json", tree(root/"tools"))
    write(root/"plan.json", plan)
    copy(parent/"candidate/sdk/lib"/LIB, root/"candidate")
    copy(parent/"dynamic/lib/libwebpdecoder.so.3", root/"decoder")
    files, links = runtime(parent, plan)
    for name, sha in files.items():
        if name.startswith(cwd+"/"):
            src = parent/name.removeprefix(cwd+"/")
        else:
            src = source/name.lstrip("/")
            if not src.is_file():
                src = src.with_name({"libpng16.so.16.48.0": "libpng16.so.16",
                                     "libz.so.1.3.1": "libz.so.1"}[src.name])
        require(digest(src) == sha, "not the M1 binary " + name)
        copy(src, root/"target"/name.lstrip("/"))
    for name, value in links.items():
        p = root/"target"/name.lstrip("/")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.symlink_to(value)
    for name in links:
        p = root/"target"/name.lstrip("/")
        require(p.resolve().is_relative_to(root/"target") and p.exists(), "bad runtime link " + name)
    before = tree(root/"target")
    provider = cwd+"/dynamic/lib/"+LIB
    system = "/usr/lib/" + arch + "-linux-gnu/"
    without = {n: v for n, v in before.items() if n not in
               {cwd+"/dynamic/lib/"+part for part in (LIB, *LINKS)}}
    other = {system+LIB: before[provider], system+"libsharpyuv.so.0": {"link": LIB}}
    rust = before | {provider: {"size": (root/"candidate").stat().st_size, "sha256": digest(root/"candidate")}}
    write(root/"expected.json", dict(calibration=before, A=before, B=rust, rollback=before,
          missing=without, coexist=rust | other, fallback=without | other, wrong=before))
    for name in ("tools", "target"):
        shutil.copytree(root/name, raw/name, symlinks=True)
    for name in ("plan.json", "scripts.json", "expected.json"):
        copy(root/name, raw/name)
    elf = raw/"elf"
    elf.mkdir()
    binary = {n: root/"target"/n.lstrip("/") for n in files if executable(root/"target"/n.lstrip("/"))}
    for name, path in {**binary, "candidate": root/"candidate", "decoder": root/"decoder"}.items():
        result = subprocess.check_output(["readelf", "-W", "-h", "-l", "-d", "-V", "--dyn-syms", path],
                                         env=dict(os.environ, LC_ALL="C"))
        (elf/(Path(name).name+".txt")).write_bytes(result)
    return root, raw


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("parent", type=Path)
    parser.add_argument("source", type=Path, help="Debian guest files")
    parser.add_argument("work", type=Path)
    parser.add_argument("model", choices=MODELS)
    parser.add_argument("--grade", choices=["D1","D2"], default="D2")
    args = parser.parse_args()
    work, source = args.work.resolve(), args.source.resolve()
    root, raw = stage(args.parent.resolve(), source, work, args.model, args.grade)
    arm = args.model == "cortex-a72"
    if (args.parent/"p1-selection.json").exists() and not arm:
        for name in ["isa","pictures"]:
            src=args.parent/name
            if name=="isa":
                copy(src,root/name)
            else:
                shutil.copytree(src,root/name)
    write(raw/"image.json",tree(root))
    cpio = work/"boot.cpio"
    with cpio.open("xb") as f:
        subprocess.run(["cpio", "--null", "--owner=0:0", "-o", "-H", "newc", "--quiet"], cwd=root,
                       input=b"".join(os.fsencode(p.relative_to(root))+b"\0" for p in sorted(root.rglob("*"))),
                       stdout=f, check=True)
    disk = work/"out.tar"
    with disk.open("xb") as f:
        f.truncate(96 << 20)
    kernel, = (source/"boot").glob("vmlinuz-*")
    qemu = Path(shutil.which("qemu-system-"+MODELS[args.model]))
    bios = qemu.parents[1]/"share/seabios/bios-256k.bin"
    command = [str(qemu), "-M", "virt" if arm else "pc", "-cpu", args.model, "-accel", "tcg",
               "-m", "1536", "-smp", "2", "-nodefaults", "-nographic", "-nic", "none", "-serial",
               "stdio", "-monitor", "none", "-no-reboot"]
    if not arm:
        command += ["-L", str(bios.parent.parent/"qemu"), "-bios", str(bios)]
    command += ["-kernel", str(kernel), "-initrd", str(cpio), "-append",
                "console=" + ("ttyAMA0" if arm else "ttyS0") + " quiet panic=-1",
                "-drive", f"if=none,id=out,file={disk},format=raw", "-device", "virtio-blk-pci,drive=out"]
    paths = [qemu, kernel, cpio, Path(sys.executable), *(Path(shutil.which(name))
             for name in ("cpio", "readelf")), *([] if arm else [bios])]
    write(raw/"vm.json", dict(command=command, files={str(p): digest(p) for p in paths},
          python=sys.version, image=digest(raw/"image.json"), qemu=subprocess.check_output(
          [qemu,"--version"], text=True), plan=digest(raw/"plan.json"), scripts=digest(raw/"scripts.json")))
    with (raw/"console.log").open("xb") as f:
        subprocess.run(command, check=True, stdout=f, stderr=f)
    require(b"D2 exit=0" in (raw/"console.log").read_bytes(), "guest failed, see console.log")
    import tarfile
    with tarfile.open(disk) as archive:
        archive.extractall(raw, filter="data")
    print(args.model, "guest completed")


if __name__ == "__main__":
    main()

# SPDX-License-Identifier: BSD-3-Clause
"""D2 offline checks for runtime contents, versioned dependencies and process roots."""
from pathlib import Path
import re
import struct

from common import HERE, LIB, LINKS, capture, digest, read, require, tree


def dynamic(file, arch):
    """Recover dynamic tags directly from the preserved ELF64 little endian binary."""
    require(capture.machine(file) == arch, "wrong ELF architecture")
    data = file.read_bytes()
    start, = struct.unpack_from("<Q", data, 40)
    size, count = struct.unpack_from("<HH", data, 58)
    sections = [struct.unpack_from("<IIQQQQIIQQ", data, start+i*size) for i in range(count)]
    dyn, = [s for s in sections if s[1] == 6]
    strings = sections[dyn[6]][4]
    tags = {1: [], 14: [], 15: [], 29: []}
    for offset in range(dyn[4], dyn[4]+dyn[5], dyn[9]):
        tag, value = struct.unpack_from("<QQ", data, offset)
        if tag in tags:
            addr = strings + value
            tags[tag].append(data[addr:data.index(b"\0", addr)].decode())
    return dict(zip(("NEEDED", "SONAME", "RPATH", "RUNPATH"), tags.values()))


def observer_decoder(tags, providers, observer, installed):
    require(tags["SONAME"] == ["libwebpdecoder.so.3"] and
            providers.get("libwebpdecoder.so.3") == "libwebpdecoder.so.3.2.0" and
            digest(observer) == digest(installed), "different observer decoder")


def elf_records(raw, parent, plan, files):
    from common import executable
    binaries = {Path(p).name: raw/"target"/p[1:] for p in files if executable(raw/"target"/p[1:])}
    binaries.update(candidate=parent/"candidate/sdk/lib"/LIB, decoder=parent/"dynamic/lib/libwebpdecoder.so.3")
    require(set(binaries) == {p.stem for p in (raw/"elf").iterdir()}, "ELF record set")
    records, providers, versions = {}, {}, {}
    for name, path in binaries.items():
        tags = dynamic(path, plan["arch"])
        log = (raw/"elf"/(name+".txt")).read_text()
        for tag, values in tags.items():
            require(re.findall(r"\("+tag+r"\).*?\[(.*?)\]", log) == values, "readelf tag " + tag)
        require(not tags["RPATH"] and tags["RUNPATH"] in ([], [plan["cwd"]+"/dynamic/lib"]),
                "unexpected search path")
        if name.startswith(("cwebp", "client", "libwebp.")):
            require("libsharpyuv.so.0" in tags["NEEDED"] and tags["RUNPATH"], "private dependency")
        if name in ("candidate", LIB):
            require(tags["SONAME"] == ["libsharpyuv.so.0"] and
                    set(re.findall(r"FUNC\s+GLOBAL\s+DEFAULT\s+\d+\s+(SharpYuv\w+)", log)) == set(capture.API),
                    "SharpYUV exports or SONAME")
        # /decoder is the independent observer, outside the target chroot.
        # It must never resolve a target DT_NEEDED, even in minimal D2.
        if name == "decoder" and plan.get("grade") == "D1":
            observer_decoder(tags, providers, path, binaries["libwebpdecoder.so.3.2.0"])
        if tags["SONAME"] and name not in ("candidate","decoder"):
            soname, = tags["SONAME"]
            require(soname not in providers, "duplicate SONAME")
            providers[soname] = name
        versions[name] = set(re.findall(r"Rev: 1 .*?Name: (\S+)", log))
        needs = {}
        for line in log.partition("Version needs section")[2].splitlines():
            if "File: " in line:
                dependency = line.split("File: ")[1].split()[0]
                needs[dependency] = []
            if "Name: " in line:
                needs[dependency].append(line.split("Name: ")[1].split()[0])
        records[name] = dict(**tags, versions=needs, sha256=digest(path))
    for name, record in records.items():
        require(set(record["NEEDED"]) <= set(providers), "missing transitive dependency " + name)
        for soname, symbols in record["versions"].items():
            require(soname in record["NEEDED"] and set(symbols) <= versions[providers[soname]],
                    "unresolved symbol version in " + name)
    for key in ("A", "B"):
        require(records["candidate" if key == "B" else LIB]["sha256"] ==
                plan["binding"][key]["files"]["lib"]["sha256"], "ELF provider")
    return records


def check_tree(actual, expected):
    require(actual == expected, "runtime tree differs from allowlist")


def layouts(raw, parent, plan, files, links):
    original = tree(raw/"target")
    require({n: f["sha256"] for n, f in original.items() if "sha256" in f} == files and
            {n: f["link"] for n, f in original.items() if "link" in f} == links, "initial runtime layout")
    lib = plan["cwd"] + "/dynamic/lib/"
    for name, target in LINKS.items():
        require(links[lib+name] == target, "wrong provider link")
    sdk = parent/"candidate/sdk/lib"/LIB
    rust = original | {lib+LIB: dict(sha256=digest(sdk), size=sdk.stat().st_size)}
    require(digest(sdk) == plan["selection"]["candidate"] != original[lib+LIB]["sha256"], "SDK file")
    for name in LINKS:
        link = sdk.parent/name
        require(link.readlink() == Path(LINKS[name]) and link.resolve() == sdk.resolve(), "SDK symlink")
    missing = {k: v for k, v in original.items() if not k.startswith(lib+"libsharpyuv.")}
    system = "/usr/lib/"+plan["arch"]+"-linux-gnu/"
    fallback = {system+LIB: original[lib+LIB], system+"libsharpyuv.so.0": dict(link=LIB)}
    expected = dict(calibration=original, A=original, B=rust, rollback=original, missing=missing,
                    coexist=rust | fallback, fallback=missing | fallback, wrong=original)
    require(read(raw/"expected.json") == expected, "preflight contents")
    return expected


def vm_setup(raw, plan, expected):
    vm = read(raw/"vm.json")
    image = read(raw/"image.json")
    scripts = read(raw/"scripts.json")
    command = vm["command"]
    require(command[command.index("-cpu")+1] == plan["model"] and
            command[command.index("-accel")+1] == "tcg" and command[command.index("-nic")+1] == "none"
            and command.count("-drive") == 1 and "-fsdev" not in command and "-virtfs" not in command,
            "unverified isolation or CPU model")
    for filename in (command[0], command[command.index("-kernel")+1], command[command.index("-initrd")+1]):
        require(len(vm["files"][filename]) == 64, "missing VM tool digest")
    require(vm["plan"] == digest(raw/"plan.json") and vm["image"] == digest(raw/"image.json")
            and vm["scripts"] == digest(raw/"scripts.json") and scripts == tree(raw/"tools"), "VM provenance")
    for name, item in scripts.items():
        require(item["sha256"] == digest(HERE.parent/name[1:]) == image["/tools"+name]["sha256"],
                "capture tool mismatch " + name)
    require(image["/init"] == scripts["/d2/init"] and
            {n[7:]: f for n, f in image.items() if n.startswith("/target/")} == expected["A"],
            "wrong initial image")
    require(image["/candidate"] == expected["B"][plan["cwd"]+"/dynamic/lib/"+LIB], "staged B")
    for name in ("plan.json", "scripts.json", "expected.json"):
        require(image["/"+name]["sha256"] == digest(raw/name), "guest input " + name)
    return vm, image


def vm_run(raw, plan, expected, image):
    results = raw/"results"
    start = read(results/"start.json")
    end = read(results/"finish.json")
    cpu = (results/"cpuinfo").read_text().strip().split("\n\n")
    for block in cpu:
        features = block.split()
        require(("avx2" in features) == (plan["model"] == "Haswell-noTSX") and
                ("asimd" if plan["arch"] == "aarch64" else "avx") in features, "CPU features")
    require(len(cpu) == 2 and start["kernel"][4] == plan["arch"] and start["kernel"][0] == "Linux"
            and start["glibc"] == plan["glibc"] and start["plan"] == digest(raw/"plan.json") and
            start["scripts"] == digest(raw/"scripts.json") and end["scripts"] == tree(raw/"tools")
            and end["target"] == expected["A"] and "D2 exit=0" in (raw/"console.log").read_text(),
            "guest did not complete or restore")
    require(start["tools"] == {n: image[n]["sha256"] for n in
            ("/usr/bin/python3", "/usr/bin/gdb", "/decoder", "/candidate")}, "guest tool identity")
    decoder = read(results/"decoder.json")
    deps = {line.split(None, 5)[-1] for line in (results/"decoder.maps").read_text().splitlines()
            if "r-xp" in line and " /" in line}
    require("/decoder" in deps and decoder == dict(decoder="/decoder", version=0x010600,
            dependencies={n: image[n]["sha256"] for n in deps}, format="RGBA8 tightly packed"),
            "fixed decoder identity")
    return start, end


def mappings(t, root, expected):
    outer = t["external"]
    require(outer["root"] == root and outer["exe"] == root+t["exe"] and
            outer["cwd"] == root+t["cwd"] and not outer["mountinfo"].strip(), "foreign mount or process root")
    mapped = t["maps"]
    require(mapped["external"].replace(" "+root+"/", " /") == mapped["raw"], "maps normalization")
    result = {}
    for line in mapped["external"].splitlines():
        fields = line.split(None, 5)
        if len(fields) != 6 or not fields[5].startswith("/"):
            continue
        region, flags, off, dev, ino, absolute = fields
        require(absolute.startswith(root+"/"), "outside runtime")
        name = absolute[len(root):]
        require(name in expected and "sha256" in expected[name], "unexpected mapping " + name)
        identity = dict(path=name, dev=[int(n,16) for n in dev.split(":")], inode=int(ino),
                        sha256=expected[name]["sha256"])
        found = result.setdefault(name, dict(**identity, code=[]))
        require(all(found[k] == v for k,v in identity.items()), "different mappings of one file")
        if "x" in flags:
            found["code"].append([int(n,16) for n in region.split("-")] + [int(off,16)])
    require(result == mapped["files"] and all(f["code"] for f in result.values()), "process file evidence")
    return {name: f["sha256"] for name, f in result.items()}

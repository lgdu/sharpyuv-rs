# SPDX-License-Identifier: BSD-3-Clause
"""GNU ld evidence for the two standard Linux static consumers."""
from pathlib import Path
import re
import shutil
import subprocess
import time

import capture
from review import read
from upstream import digest, require, write

WEBP = "libwebp.a"
SHARP = "libsharpyuv.a"
CSP = WEBP + "(picture_csp_enc.c.o)"
ENCODE = "WebPEncode"
EXPLICIT = "WebPPictureSharpARGBToYUVA"
IMPORTS = {"SharpYuvInit", "SharpYuvGetConversionMatrix", "SharpYuvConvert"}
ENV = {"PATH": "/usr/bin:/bin", "LC_ALL": "C"}
CLIENTS = ("client", "webp")
COMPILE = ["/usr/bin/cc", "-std=c11", "-O2", "-DNDEBUG", "-Wall", "-Wextra", "-Werror",
           "-I", "../d1/static/include", "-c", "../tools/static/webp.c", "-o", "webp.o"]


def command(who):
    # Both the map and member trace are part of the original A command.
    libs = [WEBP, SHARP, "-lm"] if who == "webp" else [SHARP, "-lm", "-pthread"]
    return ["/usr/bin/cc", who + ".o", *libs, f"-Wl,-Map={who}.map,--cref,-t,-t", "-o", who]


def run(cwd, cmd, prefix, allow_failure=False):
    start = time.monotonic_ns()
    p = subprocess.run(cmd, cwd=cwd, env=ENV, capture_output=True)
    (prefix.parent / (prefix.name + ".stdout")).write_bytes(p.stdout)
    (prefix.parent / (prefix.name + ".stderr")).write_bytes(p.stderr)
    record = dict(argv=cmd, env=ENV, cwd=str(cwd), status=p.returncode, start=start,
                  end=time.monotonic_ns())
    write(prefix.parent / (prefix.name + ".json"), record)
    if not allow_failure:
        require(p.returncode == 0, f"{cmd}: {p.stderr.decode()[-1000:]}")
    return record


def replace(work, archive):
    # Leave the previous sealed SDK and both installed upstream archives alone.
    dest = work / "link" / SHARP
    if archive is None:
        dest.rename(work / "controls" / "withdrawn.a")
    else:
        shutil.copyfile(archive, work / "incoming.a")
        (work / "incoming.a").chmod(0o444)
        (work / "incoming.a").replace(dest)
        require(digest(dest) == digest(archive), "installed archive")


def record_archive(work, label, name):
    out = work / "inputs" / label
    out.mkdir()
    run(work/"link", ["ar", "t", name], out/"ar")
    run(work/"link", ["nm", "-AP", name], out/"nm")
    run(work/"link", ["readelf", "-Ws", name], out/"symbols")
    write(out/"archive.json", dict(name=name, sha256=digest(work/"link"/name)))


def link(work, label, who, negative=""):
    cwd = work/"link"
    folder = work/"links"/label/who
    folder.mkdir(parents=True)
    cmd = command(who)
    if negative == "omit":
        cmd.remove(SHARP)
    # Successful binaries are moved to their permanent locations before the
    # next link. Never run with an old output or map still in place.
    exe, mapping = cwd/who, cwd/(who+".map")
    require(not exe.exists() and not mapping.exists(), "stale link output")
    files = [x for x in cmd if x.endswith((".o", ".a"))]
    inputs = {f: digest(cwd/f) if (cwd/f).exists() else None for f in files}
    record = run(cwd, cmd, folder/"link", allow_failure=True)
    if mapping.exists():
        mapping.rename(folder/"link.map")
    if exe.exists():
        exe.rename(folder/who)
    require(inputs == {f: digest(cwd/f) if (cwd/f).exists() else None for f in files},
            "link input changed")
    paths = [x for x in (folder/"link.stdout").read_text().splitlines() if x.startswith("/")]
    proof = dict(id=f"{label}/{who}", inputs=inputs, system={x: digest(x) for x in paths},
                 link=digest(folder/"link.json"), status=record["status"],
                 map=digest(folder/"link.map") if (folder/"link.map").exists() else None)
    if not record["status"]:
        proof["exe"] = capture.identity(folder/who)
        for key, args in (("names", ["nm", "-nC"]), ("global", ["nm", "-gP"]),
                          ("dynamic", ["nm", "-DgP"]),
                          ("elf", ["readelf", "-WhdV", "--dyn-syms"])):
            run(folder, [*args, who], folder/key)
    write(folder/"proof.json", proof)
    if not negative:
        require(record["status"] == 0, f"S1 link failed, see {folder}/link.stderr")
    return folder


def archive(work, label, name, expected):
    folder = work/"inputs"/label
    require(read(folder/"archive.json") == {"name": name, "sha256": expected}, "archive identity")
    members = (folder/"ar.stdout").read_text().splitlines()
    require(members and len(set(members)) == len(members), "ambiguous archive members")
    # readelf also covers empty translation units with no public symbols.
    headers = re.findall(r"^File: (.+)$", (folder/"symbols.stdout").read_text(), re.M)
    require(headers == [f"{name}({m})" for m in members], "incomplete archive symbol table")
    by_member = {f"{name}({m})": {} for m in members}
    for line in (folder/"nm.stdout").read_text().splitlines():
        obj, sym, typ, *_ = line.split()
        require(obj.startswith(name+"[") and obj.endswith("]:"), "member listing")
        by_member[name+"("+obj[len(name)+1:-2]+")"][sym] = typ
    return by_member


def symbol_groups(members):
    result = {key: set() for key in ("strong", "weak", "undefined", "weak_undefined")}
    for symbols in members.values():
        for name, kind in symbols.items():
            if kind in "wv":
                result["weak_undefined"].add(name)
            elif kind == "U":
                result["undefined"].add(name)
            elif kind in "WV":
                result["weak"].add(name)
            elif kind.isupper():
                result["strong"].add(name)
    return result


def delta(a, b):
    return {k: {"only_A": sorted(a[k] - b[k]), "only_B": sorted(b[k] - a[k])}
            for k in sorted(a)}


def check_inputs(work):
    prior = work/"d1"
    webp = archive(work, "webp", WEBP, digest(prior/"static/lib"/WEBP))
    refs = [(obj, sym, typ) for obj, symbols in webp.items() for sym, typ in symbols.items()
            if sym.startswith("SharpYuv")]
    require(sorted(refs) == sorted((CSP, sym, "U") for sym in IMPORTS),
            "bundled, weak or unexpected SharpYUV references in libwebp.a")
    supplies = {}
    for label, path in (("A", prior/"static/lib"/SHARP), ("B", prior/"candidate/sdk/lib"/SHARP)):
        supplies[label] = archive(work, label, SHARP, digest(path))
        for sym in capture.API:
            require([s[sym] for s in supplies[label].values() if sym in s and
                     s[sym] in "TWV"] == ["T"], "ambiguous provider: " + sym)
    groups = {k: symbol_groups(v) for k, v in supplies.items()}
    webp_names = symbol_groups(webp)
    analysis = dict(webp_members=len(webp), webp_imports=[list(r) for r in sorted(refs)],
                    archive_delta=delta(groups["A"], groups["B"]),
                    webp_internal=sorted(webp_names["undefined"] & webp_names["strong"]),
                    strong_collisions={k: sorted(v["strong"] & webp_names["strong"])
                                       for k, v in groups.items()})
    for who in CLIENTS:
        names = (work/"inputs"/(who+".stdout")).read_text().splitlines()
        imports = {r.split()[0] for r in names if r.split()[1] == "U"}
        sharp = {n for n in imports if n.startswith("SharpYuv")}
        if who == "webp":
            require(not sharp and {ENCODE, EXPLICIT} <= imports, "invalid WebP consumer")
        else:
            require(sharp == set(capture.API) and not any(n.startswith("WebP") for n in imports),
                    "invalid direct C consumer")
    return webp, supplies, analysis


def sections(text):
    # GNU ld wraps long Rust input-section names onto the preceding line.
    body = text.split("Linker script and memory map\n", 1)[1].split("Cross Reference Table", 1)[0]
    matches = re.findall(r"^ \.text(?:\.\S+)?\s+(0x\w+)\s+(0x\w+)\s+(\S+)$", body, re.M)
    return sorted((int(start, 16), int(start, 16)+int(size, 16), obj)
                  for start, size, obj in matches if int(size, 16))


def owner(ranges, va):
    matches = [obj for lo, hi, obj in ranges if lo <= va < hi]
    require(len(matches) == 1, f"unresolved code origin {va:#x}")
    return matches[0]


def selected(map_text, trace):
    head = map_text.split("\n\n", 2)[1]
    chosen = re.findall(r"^(lib(?:webp|sharpyuv)\.a\([^)]+\))", head, re.M)
    traced = [f"{a}({m})" for a, m in re.findall(r"^\((lib(?:webp|sharpyuv)\.a)\)(\S+)$",
                                                  trace, re.M)]
    require(chosen == traced and len(set(chosen)) == len(chosen), "map/member trace mismatch")
    return chosen


def sources(who, chosen):
    require(any(x.startswith(SHARP+"(") for x in chosen), "missing SharpYUV origin")
    webp = [x for x in chosen if x.startswith(WEBP+"(")]
    if who == "webp":
        require(CSP in webp and WEBP+"(webp_enc.c.o)" in webp, "missing WebP origin")
    else:
        require(not webp, "direct consumer linked WebP")


def association(proof, label, who, exe, link_map, separate=None):
    require(proof["id"].endswith("/"+who), "wrong consumer")
    require(proof["id"] == label+"/"+who and proof["map"] == digest(link_map),
            "wrong link map")
    require(proof["exe"]["sha256"] == digest(exe), "wrong executable")
    if separate is not None:
        require(exe.stat().st_size == separate.stat().st_size and
                digest(exe) == digest(separate) and exe.read_bytes() == separate.read_bytes(),
                "nonidentical link copy")


def verify(work, spec, label, who, members):
    folder = work/"links"/label/who
    proof = read(folder/"proof.json")
    exe = folder/who
    link_map = folder/"link.map"
    association(proof, label, who, exe, link_map)
    require(capture.machine(exe) == spec["machine"]["machine"], "wrong executable architecture")
    record = read(folder/"link.json")
    cmd = command(who)
    require(record["argv"] == spec["commands"][who] == cmd and record["status"] == proof["status"] == 0
            and record["env"] == spec["env"] == ENV and record["cwd"] == spec["cwd"]+"/link"
            and proof["link"] == digest(folder/"link.json"), "unexpected link command")
    inputs = {who+".o": spec["objects"][who], SHARP: spec["providers"][label]}
    if who == "webp":
        inputs[WEBP] = spec["webp"]
    require(inputs == proof["inputs"], "link input mismatch")
    text = link_map.read_text()
    trace = (folder/"link.stdout").read_text()
    require(set(proof["system"]) == {p for p in trace.splitlines() if p.startswith("/")},
            "system link inputs")
    require([x for x in trace.splitlines() if x in inputs] == list(filter(inputs.__contains__, cmd)),
            "actual input order")
    chosen = selected(text, trace)
    sources(who, chosen)
    require(set(chosen) <= members.keys(), "unrecorded member")
    spans = sections(text)
    names = (folder/"names.stdout").read_text()
    symbols = capture.parse_symbols(exe, names, False)
    if who == "webp":
        symbols += capture.parse_symbols(exe, names, True)
        va, = [int(s.split()[0], 16) for s in names.splitlines() if s.endswith(" T "+EXPLICIT)]
        off, = [o + va - v for o, v, length in capture.elf_offsets(exe) if v <= va < v+length]
        symbols.append(dict(fn=EXPLICIT, va=va, offset=off))
    xref = text.split("Cross Reference Table\n", 1)[1]
    for sym in symbols:
        name, va = sym["fn"], sym["va"]
        obj = owner(spans, va)
        prefix = WEBP if name in (ENCODE, EXPLICIT) else SHARP
        require(obj in chosen and obj.startswith(prefix+"("), "symbol origin " + name)
        if name not in capture.KERNELS:
            require(members[obj].get(name) == "T" and
                    re.findall(r"^"+name+r"\s+(\S+)", xref, re.M) == [obj] and
                    re.findall(r"^ +(0x[0-9a-f]+) +"+name+r"$", text, re.M) == [f"0x{va:016x}"],
                    "map definition " + name)
            if who == "webp" and name in IMPORTS:
                require(re.search(r"^"+name+r" +\S+\n +"+re.escape(CSP)+r"$", xref, re.M),
                        "missing color conversion reference")
        sym.update(path=proof["exe"]["path"], member=obj)
    elf = (folder/"elf.stdout").read_text()
    needed = re.findall(r"\(NEEDED\).*?\[(.*?)\]", elf)
    require(needed and not any("libwebp" in f or "libsharpyuv" in f for f in needed),
            "dynamic provider in executable")
    tables = {}
    for table in ("global", "dynamic"):
        lines = (folder/(table+".stdout")).read_text().splitlines()
        symbols_by_name = {s.split()[0]: s.split()[1] for s in lines}
        if table == "global":
            require(all(symbols_by_name.get(name) == "T" for name in capture.API),
                    "missing executable symbols")
        tables[table] = symbol_groups({"exe": symbols_by_name})
    return dict(exe=proof["exe"], link=proof["id"], map=proof["map"], inputs=inputs,
                needed=needed, selected=chosen, symbols=symbols), spans, tables

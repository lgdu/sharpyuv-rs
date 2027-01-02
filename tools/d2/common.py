# SPDX-License-Identifier: BSD-3-Clause
"""Frozen D2 deployment set. Reuse D1's request, ABI and event rules."""
from pathlib import Path
import os
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent/"d1"))
import capture
import replay as d1
import review
from review import read
from upstream import LIB, digest, require

PARENTS = {"aarch64": "abf7b9f0457755bea62afb165e29b3254be519bacf57cdcfa50d439c9c0d3a8f",
           "x86_64": "ad1c66f7fb4263b6efa9110f603771f6f7adf2ce327aa5b74e8294c200b92e9d"}
MODELS = {"cortex-a72": "aarch64", "IvyBridge": "x86_64", "Haswell-noTSX": "x86_64"}
LINKS = {"libsharpyuv.so.0": LIB, "libsharpyuv.so": "libsharpyuv.so.0"}
STAGES = ("calibration", "A", "B", "rollback")
EXTRA = ("coexist", "fallback", "wrong")
RULES = "v0.7-M2-D2/deployment-1"


def tree(root):
    """Hash actual files and the literal target of every symlink, never follow a directory link."""
    result = {}
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            item = {"link": os.readlink(path)}
        elif path.is_file():
            item = {"sha256": digest(path), "size": path.stat().st_size}
        else:
            require(path.is_dir(), "unexpected special file")
            continue
        result["/" + str(path.relative_to(root))] = item
    return result


def gdb_command(root, out, exe):
    return ["/usr/bin/gdb", "-nx", "-batch", "-iex", "set auto-load off",
            "-iex", "set debuginfod enabled off", "-iex", "set sysroot " + root,
            "-iex", "set exec-wrapper /usr/bin/python3 -IBS /tools/d2/enter.py " + root,
            "-ex", f"python out = {str(out)!r}", "-x", "/tools/d1/observe.py", root + exe]


def request(plan, binding, i, item, root):
    phase, case, omit = item
    rid = binding["stage"] + "/" + capture.run_name(i, phase, case, omit)
    work = Path(plan["cwd"])
    direct = case in capture.calibration.MODES
    return dict(root=root, id=rid, case=case, phase=phase, omit=omit, cwd=str(work),
                kernels=list(capture.KERNELS), argv=capture.argv(work, case, work/"runs"/rid),
                symbols=binding["sharp"] + ([] if direct else binding["encode"]))


def schedule():
    items = d1.schedule()
    # Independently exercise each rollback target before the formal sequence.
    items["rollback"].insert(0, ["F0", "one", ""])
    for key in EXTRA:
        items[key] = [["F2", "sharp", ""]]
    return items


def plan_for(parent, model, grade="D2"):
    arch = MODELS[model]
    report = read(parent/"report.json")
    p1 = (parent/"p1-selection.json").is_file()
    require(grade in ("D1", "D2") and (p1 or grade=="D2"), "deployment mode")
    manifest = read(parent/"manifest.json")
    require(digest(parent/"report.json") == PARENTS[arch] and
            read(parent/"seal.json")["sha256"] == report["manifest"] == digest(parent/"manifest.json")
            and all(manifest[k] == d1.inventory(parent/k) for k in d1.EVIDENCE
                    if not p1 or k not in ("candidate", "baseline")), "untrusted M1 parent")
    frozen = read(parent/"frozen/tools.json")
    cwd = frozen["cwd"]
    env = read(parent/"runs/A/01-F1-sharp/trace.json")["env"]
    require(all(read(p)["env"] == env for p in (parent/"runs").glob("*/*/trace.json")), "M1 launch drift")
    binding = {s: read(parent/"runs"/s/"binding.json") for s in STAGES}
    selection = report["selection"]
    if p1:
        import p1_inputs
        selection = read(parent/"p1-selection.json")
        lib = parent/"candidate/sdk/lib"/LIB
        require(selection["authority"] == p1_inputs.MANIFEST == digest(parent/"p1-manifest.json")
                and read(parent/"p1-manifest.json")[arch+"/P1/candidate/sdk.tar.gz"][1] == selection["archive"]
                and selection["original"] == report["selection"]["original"]
                and selection["candidate"] == digest(lib) == read(parent/"candidate/build.json")["raw"]["libsharpyuv_c.so"],
                "P1 replacement")
        provider = binding["B"]["files"]["lib"]
        provider["sha256"] = digest(lib)
        binding["B"]["sharp"] = [dict(item, path=provider["path"]) for item in
            capture.parse_symbols(lib,(parent/"p1.nm").read_text(),False)]
    require(selection["archive"] == digest(parent/"candidate/sdk.tar.gz"), "SDK provenance")
    cases = schedule()
    targets = {}
    for stage, items in cases.items():
        for i, (phase, case, omit) in enumerate(items):
            rid = stage + "/" + capture.run_name(i, phase, case, omit)
            direct = case in capture.calibration.MODES
            targets[rid] = dict(consumer="client" if direct else "cwebp", phase=phase, case=case,
                                provider="B" if stage in ("B", "coexist") else "A",
                                payload="planes" if direct else "stdout" if case == "version" else "webp",
                                expected_outer=len(capture.calibration.policies(case, arch == "aarch64"))
                                if direct else int(case in ("sharp", "noasm")),
                                expected_encodes=int(not direct and case != "version"))
    return dict(**({"grade":grade} if p1 else {}),rules="v0.7-M3-deploy-1" if p1 else RULES, arch=arch, model=model, cwd=cwd, env=env, binding=binding,
                selection=selection, schedule=cases, targets=targets, parent=PARENTS[arch],
                negative=["missing", "coexist", "fallback", "wrong"], glibc=report["platform"],
                debugger=read(parent/"runs/A/01-F1-sharp/trace.json")["backend"])


def runtime(parent, plan):
    """Minimal initial A installation, including the declared B system dependency."""
    files = {}
    for name in ("A/01-F1-sharp", "B/17-F1-sharp", "B/22-F1-direct"):
        for path, f in read(parent/"runs"/name/"trace.json")["maps"]["files"].items():
            if path.endswith("/"+LIB):
                continue
            require(files.setdefault(path, f["sha256"]) == f["sha256"], "system library drift")
    cwd = plan["cwd"]
    files[cwd+"/dynamic/lib/"+LIB] = plan["selection"]["original"]
    links = {}
    for name in ("4x2.rgba", "5x5.rgba", "4x2.png", "5x5.png"):
        files[cwd+"/upstream/"+name] = digest(parent/"upstream"/name)
    for p in (parent/"dynamic/lib").glob("*.so*"):
        if p.is_symlink() and cwd+"/dynamic/lib/"+p.resolve().name in files:
            links[cwd+"/dynamic/lib/"+p.name] = os.readlink(p)
    arch = plan["arch"]
    lib = "/usr/lib/" + arch + "-linux-gnu/"
    links["/lib"] = "usr/lib"
    for soname in ("libz.so.1", "libpng16.so.16"):
        name, = [p for p in files if p.startswith(lib+soname+".")]
        links[lib+soname] = Path(name).name
    if arch == "aarch64":
        links["/usr/lib/ld-linux-aarch64.so.1"] = "aarch64-linux-gnu/ld-linux-aarch64.so.1"
    else:
        links["/lib64/ld-linux-x86-64.so.2"] = "../usr/lib/x86_64-linux-gnu/ld-linux-x86-64.so.2"
    if plan.get("grade") == "D1":
        for name,item in tree(parent/"dynamic").items():
            location = cwd+"/dynamic"+name
            if "link" in item:
                links[location]=item["link"]
            else:
                files[location]=item["sha256"]
    return files, links


def executable(path):
    with path.open("rb") as stream:
        return stream.read(4)==b"\x7fELF"

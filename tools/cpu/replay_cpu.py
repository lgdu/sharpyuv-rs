#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Offline comparison of two x86-64 VM observations with a trusted M1 archive."""
import argparse
from collections import Counter
from pathlib import Path
import sys

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("parent", type=Path)
parser.add_argument("work", type=Path)
parser.add_argument("--first", action="store_true")
parser.add_argument("--output", type=Path)
args = parser.parse_args()
parent, work = args.parent.resolve(), args.work.resolve()
sys.path.insert(0, str(parent/"tools/static"))
import static_replay as frozen
from upstream import digest, inventory, require, write
from review import read, reject
from compare import equal, requests

VM = {"IvyBridge": False, "Haswell-noTSX": True}


def identity(fresh, original):
    require(fresh["path"] == original["path"] and fresh["sha256"] == original["sha256"],
            "different M1 executable or provider")
    return fresh


def isa(cpu, check, enabled):
    require(cpu and all(("avx2" in block.split()) == enabled and "avx" in block.split()
                        for block in cpu.strip().split("\n\n")), "unexpected guest CPUID")
    require(check["cpuid_avx2"] == int(enabled) and check["xcr0_low"] & 6 == 6 and
            check["vpaddd_sigill"] == int(not enabled), "instruction restriction not proven")


def compare_vm(folder, enabled, plan, targets, reference):
    meta = folder/"observations"
    cpu, check = (meta/"cpuinfo").read_text(), read(meta/"isa.json")
    isa(cpu, check, enabled)
    reject("instruction restriction not proven", isa, cpu, dict(check, vpaddd_sigill=int(enabled)), enabled)
    require(read(meta/"inputs.json") == plan["extra"] == inventory(work/"raw/pictures"), "extra fixtures")
    require(read(folder/"plan.json") == plan and digest(folder/"guest.py") == plan["runner"],
            "guest script or inputs changed")
    seen, rows, baseline, extra = set(), [], {}, []
    last = 0
    for stage in frozen.STAGES:
        dd, sd = (folder/name/"runs"/stage for name in ("d1-smoke", "m1-static"))
        db = read(dd/"binding.json")
        expected = read(parent/"d1/runs"/stage/"binding.json")
        require(expected == plan["dynamic"][stage] and
                db == dict(expected, files={k: identity(db["files"][k], f)
                           for k, f in expected["files"].items()}), "different dynamic binding")
        group = "B" if stage == "B" else "A"
        static = read(meta/(stage+".json"))
        for who, binding in static.items():
            original = targets[group][who][0]
            require(original == plan["static"][original["link"]] and
                    binding == dict(original, exe=identity(binding["exe"], original["exe"])),
                    "different static link")
        schedule = plan["schedule"][stage]
        required = [*frozen.trace.cal.F0] if stage != "rollback" else ["one"]
        require(schedule == [["F0", "client", c, ""] for c in required] +
                [["F0", "webp", "sharp", "residue"]] +
                [[p, who, c, ""] for who, cases in (("webp", ("sharp", "small")),
                  ("client", ("direct", "options"))) for p in ("F1", "F2") for c in cases],
                "guest coverage")
        names = [frozen.capture.run_name(i, phase, case, omit)
                 for i, (phase, who, case, omit) in enumerate(schedule)]
        requests(names, [p.name for p in dd.iterdir() if p.is_dir()])
        requests(names, [p.name for p in sd.iterdir()])
        for i, item in enumerate(schedule):
            phase, who, case, omit = item
            for kind, out in (("D", dd/names[i]), ("S", sd/names[i])):
                if kind == "D":
                    result = frozen.review.inspect(out, db, phase, case, omit, enabled)
                else:
                    request = frozen.trace.request(plan, static[who], stage, i, item)
                    result = frozen.trace.inspect(out, request, static[who], targets[group][who][1], enabled)
                t = read(out/"trace.json")
                key = (t["pid"], t["ticks"])
                require(t["start"] > last and key not in seen and t["abi"] == "x86_64-linux-gnu",
                        "missing execution boundary")
                seen.add(key)
                last = t["finish"]
                payload = (out/("planes" if who == "client" else "webp")).read_bytes()
                # Compare to the same fixture from the original AVX2 validation.
                old = ("d1/runs" if kind == "D" else "runs")
                record = ("calibration" if kind == "D" and phase == "F0" else "A")
                pattern = f"*-{phase}-{case}" + ("-"+omit if omit else "")
                source = sorted((parent/old/record).glob(pattern))[0]/("planes" if who == "client" else "webp")
                if case == "zero":
                    require(not payload and not source.stat().st_size, "nonempty zero control")
                else:
                    equal(kind + "/" + result["id"], source.read_bytes(), payload)
                    equal("guest comparison", reference.setdefault((kind, case), payload), payload)
                if case == "sharp" and phase == "F1":
                    baseline[kind+"/"+stage] = result["kernels"]["native"]
                rows.append(dict(linkage=kind, phase=phase, case=case, **{
                    k: result[k] for k in ("id", "pid", "size", "output", "kernels", "cleared", "caller")
                    if k in result}))
        for name, (_, sha) in sorted(plan["extra"].items()):
            file = meta/(stage+"-"+Path(name).stem+".webp")
            info = read(file.with_suffix(".json"))
            argv = [db["files"]["cwebp"]["path"], "-quiet", "-q", "75", "-m", "4",
                    "-sharp_yuv", "/workspace/pictures/"+name, "-o",
                    "/workspace/observations/"+file.name]
            require(info["status"] == 0 and info["argv"] == argv and info["input"] == sha and
                    info["exe"] == db["files"]["cwebp"]["sha256"] and
                    info["library"] == db["files"]["lib"]["sha256"] and info["output"] == digest(file),
                    "extra encode identity")
            data = file.read_bytes()
            require(data[:4] == b"RIFF" and data[8:12] == b"WEBP" and
                    int.from_bytes(data[4:8],"little")+8 == len(data), "extra WebP")
            equal(name, reference.setdefault(("extra", name), data), data)
            extra.append(dict(stage=stage, picture=name, bytes=len(data), sha256=info["output"]))
    return dict(isa=check, kernels=baseline, counts=dict(Counter(r["phase"] for r in rows)),
                records=rows, supplemental_cwebp=extra)


def compute():
    require(read(work/"seal.json")["sha256"] == digest(work/"manifest.json") and
            read(work/"manifest.json") == inventory(work/"raw"), "missing or changed data")
    require(digest(__file__) == digest(work/"raw/replay_cpu.py"), "wrong verifier")
    original = frozen.compute(parent)
    frozen.d1.match(read(parent/"report.json"), original)
    plan = read(work/"raw/plan.json")
    staging = read(work/"raw/staging.json")
    require(plan["isa"] == digest(work/"raw/isa") == staging["isa"][1] and
            plan["gdb"] == staging["usr/bin/gdb"][1] and
            plan["runner"] == digest(work/"raw/guest.py") == staging["workspace/guest.py"][1],
            "different guest tools")
    for name, identity_record in plan["static"].items():
        who = name.split("/")[-1]
        require(staging["workspace/m1-static/links/"+name+"/"+who][1] ==
                identity_record["exe"]["sha256"] and staging["workspace/"+name+".map"][1] ==
                identity_record["map"], "wrong deployed static executable or map")
    require(staging["workspace/rust"][1] == digest(parent/"d1/candidate/sdk/lib/libsharpyuv.so.0.1.2")
            and staging["workspace/original"][1] == digest(parent/"d1/upstream/libsharpyuv.so.0.1.2"),
            "wrong deployment library")
    spec = frozen.check_spec(parent)
    require(plan["parent"] == digest(parent/"report.json") and
            all(plan[k] == spec[k] for k in ("sdk", "scripts", "build_id", "pictures", "cwd")),
            "M1 parent mismatch")
    targets, _, _ = frozen.verify_links(parent, spec)
    reference = {}
    machines = {model: compare_vm(work/"raw"/model, enabled, plan, targets, reference)
                for model, enabled in VM.items()}
    return dict(scope="M1 x86-64 CPU checks under QEMU TCG", sdk=plan["sdk"], parent=plan["parent"],
                manifest=digest(work/"manifest.json"), machines=machines)


if __name__ == "__main__":
    result = compute()
    if args.first:
        write(work/"report.json", result)
    else:
        frozen.d1.match(read(work/"report.json"), result)
        if args.output:
            write(args.output, result)
            require(digest(args.output) == digest(work/"report.json"), "replay digest mismatch")
    for model, evidence in result["machines"].items():
        print(model, evidence["counts"], evidence["kernels"])

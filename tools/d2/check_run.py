# SPDX-License-Identifier: BSD-3-Clause
"""Reconcile D2 observations with the approved D1 consumers and exact M1 outputs."""
from collections import Counter
from pathlib import Path

from common import (EXTRA, LIB, STAGES, capture, d1, digest, gdb_command, plan_for,
                    read, request, require, review, runtime)
from deployment import check_tree, elf_records, layouts, mappings, vm_run, vm_setup

compare = d1.compare
reject = review.reject


def launch(directory, plan, mode, parent, previous):
    info = read(directory/(mode+".json"))
    failed = mode == "missing"
    cwd = Path(plan["cwd"])
    env = dict(s.split("=", 1) for s in plan["env"])
    if mode == "immediate":
        env.update(LD_DEBUG="bindings", LD_BIND_NOW="1")
    args = capture.argv(cwd, "version" if mode == "immediate" else "sharp", cwd)
    require(info["argv"] == args and info["env"] == env and info["cwd"] == str(cwd)
            and info["root"] == ("/negative" if failed else "/target")
            and info["pid"] > 0 and previous < info["start"] < info["finish"]
            and info["exit"] == (127 if failed else 0), "isolated startup")
    log = (directory/(mode+".stderr")).read_text()
    out = (directory/(mode+".stdout")).read_bytes()
    if failed:
        require("libsharpyuv.so.0: cannot open shared object file" in log and
                not out and not (directory/"plain.webp").exists(), "missing-library control")
    elif mode == "immediate":
        compare.equal("version", (parent/"runs/A/05-F1-version/stdout").read_bytes(), out)
        for name in ("SharpYuvInit", "SharpYuvGetConversionMatrix", "SharpYuvConvert", "SharpYuvGetVersion"):
            consumer = args[0] if name.endswith("Version") else str(cwd/"dynamic/lib/libwebp.so.7")
            line = f"binding file {consumer} [0] to {cwd}/dynamic/lib/libsharpyuv.so.0 [0]"
            require(any(line in row and row.endswith(chr(96)+name+"'") and
                        row.split(":")[0].strip() == str(info["pid"]) for row in log.splitlines()),
                    "loader binding " + name)
    else:
        for suffix in ("webp", "rgba"):
            compare.equal("standalone "+suffix, (parent/"runs/A/01-F1-sharp"/suffix).read_bytes(),
                          (directory/("plain."+suffix)).read_bytes())
    return info["finish"]


def check_binding(plan, parent, folder, bindings):
    stage = folder.name
    bind = read(folder/"binding.json")
    reference = stage if stage in STAGES else "B"
    original = plan["binding"][reference]
    require(set(bind["files"]) == set(original["files"]), "binding file set")
    for key, f in original["files"].items():
        actual = bind["files"][key]
        require(actual["path"] == f["path"] and actual["sha256"] == f["sha256"], "M1 file " + key)
        if stage in ("A", "B", "rollback") and key != "lib":
            require(actual == bindings["calibration"]["files"][key], "consumer replaced")
    require(bind == dict(original, stage=stage, files=bind["files"]), "M1 symbol binding")
    if stage in STAGES:
        for key, file, nm in (("sharp", "lib", "sharp.nm"), ("encode", "webp", "webp.nm")):
            source = (parent/"candidate/sdk/lib"/LIB if stage == "B" else parent/"upstream"/LIB)
            if file == "webp":
                source = parent/"dynamic/lib/libwebp.so.7"
            listing = parent/"runs"/stage/nm
            if stage=="B" and file=="lib" and "grade" in plan:
                listing=parent/"p1.nm"
            symbols = capture.parse_symbols(source, listing.read_text(), file == "webp")
            require(bind[key] == [dict(sym, path=bind["files"][file]["path"]) for sym in symbols],
                    "recomputed ELF offset")
    elif stage != "coexist":
        require(bind["files"] == bindings["coexist"]["files"], "changed wrong-provider control")
    return bind


def orig_maps(parent, stage, direct, fallback):
    base = "B" if stage in ("B", "coexist") else "A"
    name = {"A": ("01-F1-sharp", "06-F1-direct"), "B": ("17-F1-sharp", "22-F1-direct")}[base][direct]
    files = read(parent/"runs"/base/name/"trace.json")["maps"]["files"]
    expected = {name:f["sha256"] for name, f in files.items()}
    if base=="B" and (parent/"p1-selection.json").is_file():
        original, = [p for p in expected if p.endswith("/"+LIB)]
        expected[original]=digest(parent/"candidate/sdk/lib"/LIB)
    if fallback:
        original, = [p for p in expected if p.endswith("/"+LIB)]
        expected[fallback] = expected.pop(original)
    return expected


def check_output(info, folder, t, rid, payload):
    require(info == dict(id=rid, session=t["session"], pid=t["pid"], ticks=t["ticks"],
            request=digest(folder/"request.json"), trace=digest(folder/"trace.json"),
            payload=digest(folder/payload)), "output request mismatch")


def output(parent, folder, target, t, reference):
    name, case = target["payload"], target["case"]
    rid = t["id"]
    check_output(read(folder/"output.json"), folder, t, rid, name)
    source = "calibration" if target["phase"] == "F0" else "A"
    sample = sorted((parent/"runs"/source).glob("*-"+target["phase"]+"-"+case))[0]
    result = {}
    for kind in ([name, "rgba"] if name == "webp" else [name]):
        data = (folder/("webp.raw" if kind == "rgba" else kind)).read_bytes()
        original = (sample/kind).read_bytes()
        if case == "zero":
            require(not original and not data, "incorrect zero-call output")
            continue
        layout = compare.YUV_4X2 if case in ("direct", "options") else ()
        compare.equal(rid+" M1/"+kind, original, data, planes=layout)
        key = ("direct" if case == "options" else case, kind)
        compare.equal(rid+"/"+kind, reference.setdefault(key, data), data, planes=layout)
        if kind == "rgba":
            require(len(data) == (32 if case == "small" else 100), "decode size")
            result["rgba"] = digest(folder/"webp.raw")
    return result


def check_session(plan, folder, bind, i, item, previous, seen, tools):
    root = "/negative" if bind["stage"] in EXTRA else "/target"
    req = request(plan, bind, i, item, root)
    t = read(folder/"trace.json")
    session = read(folder/"session.json")
    require(read(folder/"request.json") == dict(req, binding=digest(folder.parent/"binding.json"))
            and req["id"] == t["id"] and t["argv"] == req["argv"] and t["cwd"] == plan["cwd"]
            and t["exe"] == req["argv"][0] and t["env"] == plan["env"] and t["exit"] == 0, "execution identity")
    require(session["command"] == gdb_command(root, "/results/"+req["id"], req["argv"][0])
            and session["status"] == 0 and session["gdb"] == tools["/usr/bin/gdb"]
            and session["env"] == capture.ENV and t["abi"] == plan["arch"]+"-linux-gnu"
            and t["backend"] == plan["debugger"] and t["clock"] == "CLOCK_MONOTONIC"
            and previous < session["start"] <= t["start"] < t["finish"] <= session["finish"],
            "observer identity or interval")
    key = (t["pid"], t["ticks"])
    require(t["session"] not in seen and key not in seen and t["pid"] > 0 and t["ticks"] > 0,
            "reused process or observation")
    seen.update((key, t["session"]))
    require(t["event_count"] == len(t["events"]), "truncated trace")
    if item[0] == "F2":
        require(t["stop"] < t["maps"]["ns"] < t["states"][2]["ns"], "F2 mapping interval")
    else:
        require(t["start"] < t["maps"]["ns"] < t["resume"], "F1 mapping interval")
    return t, root, session["finish"]


def pair_addresses(t, binding):
    """Report actual entry PCs separately from file offsets and from internal calls."""
    calls = {}
    for event in t["events"]:
        if event["kind"] == "enter" and event["caller"] != LIB:
            symbol, = [s for s in binding["sharp"]+binding["encode"] if s["fn"] == event["fn"]]
            calls[event["fn"]] = dict(pc=event["pc"], caller=event["caller"],
                                      provider=symbol["path"], offset=symbol["offset"])
    return calls


def check_stage(parent, raw, plan, expected, stage, state):
    folder = raw/"results"/stage
    previous = state["last"]
    for key in ("before", "after"):
        check_tree(read(folder/(key+".json"))["tree"], expected[stage])
    before = read(folder/"before.json")["ns"]
    require(previous < before, "overlap at provider switch")
    previous = before
    if stage == "missing":
        previous = launch(folder, plan, "missing", parent, previous)
    else:
        bind = state["bindings"][stage] = check_binding(plan, parent, folder, state["bindings"])
        if stage in STAGES:
            for mode in ("immediate", "plain"):
                previous = launch(folder, plan, mode, parent, previous)
    for i, item in enumerate(plan["schedule"].get(stage, [])):
        phase, case, omit = item
        run = folder/capture.run_name(i, *item)
        t, root, previous = check_session(plan, run, bind, i, item, previous, state["seen"], state["tools"])
        rid = t["id"]
        target = plan["targets"][rid]
        direct = target["consumer"] == "client"
        deps = mappings(t, root, expected[stage])
        fallback = "/usr/lib/"+plan["arch"]+"-linux-gnu/"+LIB if stage == "fallback" else None
        require(deps == orig_maps(parent, stage, direct, fallback), "mapped dependencies differ from M1")
        if stage in ("fallback", "wrong"):
            review.lifecycle(t, "F2")
            reject("identity lib", review.identity, t, bind, False)
            actual = fallback or bind["files"]["lib"]["path"]
            require(deps[actual] == plan["selection"]["original"], "unproven wrong provider")
            row = dict(id=rid, pid=t["pid"], library=deps[actual], rejected="identity lib",
                       output=digest(run/"webp"), size=(run/"webp").stat().st_size)
        else:
            row = review.inspect(run, bind, phase, case, omit, plan["model"] == "Haswell-noTSX")
        if phase == "F1":
            require(state["calibration"][stage], "missing target calibration")
            if direct:
                require(row["caller"]["calls"] == row["caller"]["successes"] == target["expected_outer"],
                        "direct conversion count")
            elif case != "version":
                require(row["SharpYuvConvert"] == target["expected_outer"] and
                        row["WebPEncode"] == target["expected_encodes"], "encoder call count")
            row["calls"] = pair_addresses(t, bind)
            row["calibrations"] = state["calibration"][stage][:]
            if case == "sharp":
                state["positive"][stage] = t
        elif phase == "F0" and not omit:
            state["calibration"][stage].append(rid)
        row.update(output(parent, run, target, t, state["reference"]))
        row.update(phase=phase, case=case, stage=stage, session=t["session"], consumer=target["consumer"],
                   binding=digest(folder/"binding.json"), request=digest(run/"request.json"),
                   trace=digest(run/"trace.json"), evidence="results/"+rid)
        state["requests"].append(row)
    end = read(folder/"after.json")["ns"]
    require(previous < end, "stage end")
    state["last"] = end


def preflight(plan, observed):
    """Independent D2 smoke roster. Count each case even when both manifests omit it."""
    approved = []
    for stage in ("calibration", "A", "B", "rollback"):
        names = []
        if stage in ("calibration", "B"):
            names.extend("F0-"+s for s in ("one", "zero", "one", "hundred", "error", "cold",
                         "policy", "concurrent", "sharp", "small", "sharp", "small-all", "sharp",
                         "small-convert", "sharp", "small", "sharp-residue"))
        elif stage == "rollback":
            names.extend(("F0-one", "F0-sharp"))
        else:
            names.append("F0-sharp")
        if stage != "calibration":
            for phase in ("F1", "F2"):
                names.extend(phase+"-"+s for s in ("sharp", "small", "noasm", "off", "version", "direct", "options"))
        approved += [f"{stage}/{i:02}-{name}" for i, name in enumerate(names)]
    approved += [key+"/00-F2-sharp" for key in ("coexist", "fallback", "wrong")]
    compare.requests(approved, list(plan["targets"]))
    compare.requests(approved, observed)
    return approved


def negative_checks(state, layout, plan, results):
    traces, binds = state["positive"], state["bindings"]
    for stage, other in (("A","B"), ("B","A"), ("rollback","B")):
        d1.controls(binds[stage], binds[other], traces[stage])
    t = traces["B"]
    entries = review.lifecycle(t, "F1")
    review.paired(t, entries)
    reject("missing return", review.paired, dict(t, events=t["events"][:-1]), entries)
    reject("consumer type", review.identity, dict(t, exe=binds["B"]["files"]["client"]["path"]),
           binds["B"], False)
    reject("runtime tree differs from allowlist", check_tree, layout["coexist"], layout["B"])
    reject("runtime tree differs from allowlist", check_tree, layout["wrong"], layout["B"])
    extra = dict(layout["B"], **{"/usr/bin/cc": {"sha256": "not a runtime file"}})
    reject("runtime tree differs from allowlist", check_tree, extra, layout["B"])
    failed = dict(t["external"], root="/")
    reject("foreign mount or process root", mappings, dict(t, external=failed), "/target", layout["B"])
    plain = read(results/"B/24-F2-sharp/trace.json")
    reject("F2 has instrumentation", review.lifecycle, dict(plain, backend_changes=[[1,"created",1]]), "F2")
    folder = results/t["id"]
    reject("output request mismatch", check_output, read(results/"B/18-F1-small/output.json"),
           folder, t, t["id"], "webp")
    target = "B/17-F1-sharp"
    ids = [r["id"] for r in state["requests"]]
    shortened = [i for i in ids if i != target]
    reject(f"missing ['{target}'], duplicate [], unexpected []", preflight, plan, shortened)
    reject(f"missing ['{target}'], duplicate [], unexpected []", preflight,
           dict(plan, targets={k: plan["targets"][k] for k in shortened}), shortened)
    reject(f"missing [], duplicate ['{target}'], unexpected []", preflight, plan, ids + [target])
    data = state["reference"]["direct","planes"]
    altered = bytearray(data)
    altered[8] ^= 1
    reject(f"direct: byte 8 U(0,0), expected {data[8]:02x} got {altered[8]:02x}, lengths 12 and 12",
           lambda: compare.equal("direct", data, altered, planes=compare.YUV_4X2))
    return ["stale binding", "missing libwebp", "unreleased probe", "lost return", "wrong consumer",
            "system copy", "same-name substitution", "build tool in root", "wrong root", "F2 reattach",
            "output swap", "missing run", "common omission", "duplicate run", "U(0,0) byte 8"]


def compute_vm(raw, parent, model, grade="D2"):
    plan = plan_for(parent, model, grade)
    require(plan == read(raw/"plan.json"), "different schedule or M1 parent")
    files, links = runtime(parent, plan)
    expected = layouts(raw, parent, plan, files, links)
    vm, image = vm_setup(raw, plan, expected)
    records = elf_records(raw, parent, plan, files)
    require(image["/decoder"]["sha256"] == records["decoder"]["sha256"], "decoder substitution")
    start, end = vm_run(raw, plan, expected, image)
    results = raw/"results"
    # Bind each expected request to a unique directory and to the actual files produced.
    directories = [str(p.relative_to(results)) for p in results.glob("*/*") if p.is_dir()]
    preflight(plan, directories)
    require({p.name for p in results.iterdir() if p.is_dir()} == set(expected), "stage roster")
    state = dict(last=start["ns"], tools=start["tools"], seen=set(), bindings={}, reference={},
                 positive={}, requests=[], calibration={s: [] for s in STAGES})
    for stage in (*STAGES, "missing", *EXTRA):
        if stage in ("A", "rollback"):
            state["calibration"][stage].extend(state["calibration"]["calibration"])
        check_stage(parent, raw, plan, expected, stage, state)
    require(state["last"] < end["ns"], "missing final state")
    compare.requests(directories, [r["id"] for r in state["requests"]])
    for row in state["requests"]:
        provider = plan["targets"][row["id"]]["provider"]
        require(row["library"] == plan["selection"]["candidate" if provider == "B" else "original"],
                "wrong observed provider")
    refs = state["reference"]
    require(refs["sharp", "webp"] != refs["off", "webp"], "insensitive fixture")
    requests = [r for r in state["requests"] if r["stage"] in STAGES]
    primary = [r for r in requests if r["phase"] in ("F1", "F2") and r["case"] == "sharp"]
    require(len(primary) == 6 and len({(r["output"],r["rgba"]) for r in primary}) == 1, "primary sequence")
    ids = [state["bindings"][s]["files"]["lib"]["inode"] for s in ("A", "B", "rollback")]
    require(len(set(ids)) == 3 and state["bindings"]["calibration"]["files"] ==
            state["bindings"]["A"]["files"], "provider switch not observed")
    checks = negative_checks(state, expected, plan, results)
    scope = {
        "1_upstream": "inherited from verified M1 parent",
        "2_consumers": "same consumers, cwd, environment and dependencies",
        "3_deployment": "clean D2 runtime and CPU policy verified in this guest",
        "4_provenance": "binding, ELF offsets, entry PCs and SDK checked",
        "5_execution": "deployment cases only, full M2 matrix pending",
        "6_results": "deployment outputs match, full fault suite pending",
        "7_evidence": "deployment controls only, independent receipt required",
    }
    return dict(platform=plan["arch"], runtime=start, model=model, manifest=vm["image"],
                qemu=vm["qemu"], prefix=plan["cwd"], selection=plan["selection"], environment=plan["env"],
                counts=dict(Counter(row["phase"] for row in requests)), primary=primary,
                codec=records, provider_inodes=ids, additional_mappings=read(parent/"report.json")["additional_mappings"],
                parent=plan["parent"], package_plan=vm["plan"], scripts=vm["scripts"], scope=scope,
                standalone=["calibration","A","B","rollback"], checks=checks,
                isolation={"missing":"loader exit 127", "coexist":"private Rust selected",
                           "fallback":"system upstream rejected", "wrong":"same-name upstream rejected"},
                requests=state["requests"], deployment="D2 pass", compatibility="not evaluated")

#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Recompute the D1 smoke report using only sealed data, no subprocesses."""
import argparse
from pathlib import Path

import calibration
import capture
import compare
import package
import review
from review import read, reject
from upstream import LIB, SHA, digest, inventory, require, write

EVIDENCE = ("upstream", "dynamic", "static", "frozen", "baseline", "candidate", "runs")
STAGES = ("calibration", "A", "B", "rollback")


def schedule():
    calibration_runs = [["F0", mode, ""] for mode in calibration.F0]
    # Positive brackets for the bypass, both real omissions and recovery.
    brackets = [["F0", case, omit] for case, omit in (
        ("sharp", ""), ("small", ""), ("sharp", ""), ("small", "all"),
        ("sharp", ""), ("small", "convert"), ("sharp", ""), ("small", ""),
        ("sharp", "residue"))]
    formal = [[phase, case, ""] for phase in ("F1", "F2") for case in capture.CASES]
    return {"calibration": calibration_runs + brackets,
            "A": [["F0", "sharp", ""]] + formal,
            "B": calibration_runs + brackets + formal,
            "rollback": [["F0", "sharp", ""]] + formal}


def evidence(work):
    return {name: inventory(work/name) for name in EVIDENCE}


def seal(work):
    for name in EVIDENCE:
        for file in (work/name).rglob("*"):
            if file.is_file() and not file.is_symlink():
                file.chmod(file.stat().st_mode & 0o555)
    write(work/"manifest.json", evidence(work))
    write(work/"seal.json", {"sha256": digest(work/"manifest.json")})


def check_baseline(root):
    old = package.verify(root)
    require(old["baseline"] and old["commit"] == package.BASE, "unexpected Rust baseline")
    for label in ("unversioned", "versioned"):
        status = read(root/label/"status.json")
        require(status["library"] == old["artifacts"]["libsharpyuv_c.so"]["sha256"],
                "baseline artifact mismatch")
        log = (root/label/"loader.log").read_text()
        if label == "versioned":
            require(status["exit"] != 0 and "undefined symbol: SharpYuvInit" in log,
                    "baseline must fail on missing SharpYuvInit")
        else:
            require("libsharpyuv.so.0" in log, "missing runtime-name check")
            fallback = [line.split("calling init: ")[-1].strip() for line in log.splitlines()
                        if "calling init: " in line and "libsharpyuv.so.0" in line]
            require(fallback or status["exit"] != 0, "unverified fallback")
    return {"commit": old["commit"], "unversioned_fallback": fallback,
            "versioned": "undefined symbol: SharpYuvInit"}


def tool_check(files, hashes):
    for name, (_, sha) in files.items():
        require(hashes.get(name) == sha, "tool mismatch " + name)


def verify_binding(work, tools, stage, selection):
    root = work/"runs"/stage
    binding = read(root/"binding.json")
    files = binding["files"]
    rust = stage == "B"
    provider = work/("candidate/sdk/lib" if rust else "upstream")/LIB
    expected = dict(tools["consumers"])
    for name in [LIB, *package.LINKS]:
        expected["lib/" + name] = [provider.stat().st_size, digest(provider)]
    require(read(root/"installed.json") == expected, "unplanned install difference")
    require(binding["stage"] == stage and files["lib"]["sha256"] ==
            selection["candidate" if rust else "original"] == digest(provider),
            "provider provenance")
    prefix = Path(tools["cwd"])
    lib = prefix/"dynamic/lib"
    for key, path in (("lib", lib/LIB), ("webp", lib/"libwebp.so.7"),
                      ("client", prefix/"upstream/client"), ("cwebp", prefix/"dynamic/bin/cwebp")):
        relative = path.relative_to(prefix)
        # The installed tree has already rolled back to A. The B file
        # must match the separately retained SDK, even at the same path.
        snapshot = provider if key == "lib" else work/relative
        require(files[key]["sha256"] == digest(snapshot), "consumer " + key)
        if key == "webp":
            path = lib / (work/relative).resolve().name
        require(files[key]["path"] == str(path), "installation path " + key)
    for group, file, key in (("sharp", provider, "lib"), ("encode", work/"dynamic/lib/libwebp.so.7", "webp")):
        raw = (root/("sharp.nm" if group == "sharp" else "webp.nm")).read_text()
        symbols = capture.parse_symbols(file, raw, group == "encode")
        require(binding[group] == [dict(item, path=files[key]["path"]) for item in symbols],
                "ELF symbol offsets")
    log = (root/"immediate.log").read_text()
    require(read(root/"immediate.json")["exit"] == 0, "immediate binding failed")
    for fn in (review.GET, review.VERSION, calibration.INIT, calibration.CONVERT):
        source = prefix/"dynamic/bin/cwebp" if fn == review.VERSION else lib/"libwebp.so.7"
        require(any(f"binding file {source} [0] to {lib}/libsharpyuv.so.0 [0]" in line
                    and line.endswith(chr(96) + fn + "'") for line in log.splitlines()),
                "wrong immediate binding " + fn)
    return binding


def controls(binding, other, trace):
    # Exercise the intended deep checks on copies, bypassing the outer manifest.
    reject("identity lib", review.identity, trace, other, False)
    webp = binding["files"]["webp"]["path"]
    missing = dict(trace["maps"]["files"])
    del missing[webp]
    reject("identity webp", review.identity, dict(trace, maps=dict(trace["maps"], files=missing)),
           binding, False)
    number, = [c["bp"] for c in trace["changes"] if c.get("fn") == review.ENCODE
               and c["kind"] == "entry"]
    partial = [c for c in trace["changes"] if c["action"] != "delete" or c["bp"] != number]
    reject(f"unreleased probes [{number}]", review.lifecycle, dict(trace, changes=partial), "F1")


def prepared_inputs(work):
    record = read(work/"upstream/cross.json")
    require(record["prefix"] == str(work) and not (work/"runs").exists(), "wrong guest prefix or reused runs")
    for folder, files in record["trees"].items():
        require(inventory(work/folder) == files, "changed cross input " + folder)
    require(digest(work/"candidate/sdk.tar.gz") == record["sdk"], "wrong prepared SDK")
    return record


def platform_check(work, tools):
    arch = tools["machine"]["machine"]
    require(arch in ("x86_64", "aarch64") and tools["machine"]["system"] == "Linux" and
            tools["avx2"] == ("avx2" in tools["cpu"].split()), "unsupported CPU or system")
    if arch == "aarch64":
        require("asimd" in tools["cpu"].split() and not tools["avx2"], "AArch64 ASIMD missing")
    for name in ("dynamic/bin/cwebp", "dynamic/lib/libwebp.so.7", "upstream/client", "upstream/"+LIB):
        require(capture.machine(work/name) == arch, "ELF machine " + name)
    return arch


def compute(work):
    manifest = digest(work/"manifest.json")
    require(read(work/"seal.json") == {"sha256": manifest}, "manifest identity")
    require(evidence(work) == read(work/"manifest.json"), "evidence missing or changed")
    tools = read(work/"frozen/tools.json")
    arch = platform_check(work, tools)
    hashes = {p.name: digest(p) for p in Path(__file__).resolve().parent.glob("*")
              if p.suffix in (".py", ".c")}
    tool_check(tools["files"], hashes)
    reject("tool mismatch compare.py", tool_check, tools["files"], dict(hashes, **{"compare.py": "old"}))
    require(tools["schedule"] == schedule() and tools["tarball"] == SHA and
            tools["upstream"] == inventory(work/"upstream") and
            tools["consumers"] == inventory(work/"dynamic"), "frozen inputs")
    decoder = read(work/"runs/decoder.json")
    require(decoder["version"] == 0x010600 and decoder["dependencies"][decoder["decoder"]] ==
            digest(work/"dynamic/lib/libwebpdecoder.so.3"), "decoder provenance")
    selection = read(work/"frozen/selection.json")
    sdk = package.verify(work/"candidate")
    build = read(work/"candidate/build.json")
    require(build["target"] == arch+"-unknown-linux-gnu" and
            capture.machine(work/"candidate/sdk/lib"/LIB) == arch, "Rust target")
    if tools["prepared"]:
        prepared = read(work/"upstream/cross.json")
        require(arch == "aarch64" and prepared["commit"] == build["commit"] and
                prepared["prefix"] == tools["cwd"] and prepared["sdk"] == sdk["sha256"] and
                all(inventory(work/name) == prepared["trees"][name]
                    for name in ("candidate", "static", "dynamic")), "cross build mismatch")
    require(selection["tools"] == digest(work/"frozen/tools.json") and
            selection["archive"] == sdk["sha256"] and selection["build_id"] == sdk["build_id"]
            and sdk["upstream"][LIB] == selection["original"] and build["commit"] == tools["commit"]
            and sdk["upstream"]["libsharpyuv.a"] == digest(work/"upstream/libsharpyuv.a"),
            "candidate selection")
    for name, (_, sha) in tools["files"].items():
        require(build["files"]["tools/d1/" + name] == sha, "uncommitted validation tool")
    results = []
    reference, bindings, main, pids = {}, {}, {}, set()
    environment = None
    per_stage = {}
    last = 0
    for stage in STAGES:
        root = work/"runs"/stage
        bind = bindings[stage] = verify_binding(work, tools, stage, selection)
        items = tools["schedule"][stage]
        names = [capture.run_name(i, *item) for i, item in enumerate(items)]
        compare.requests(names, [p.name for p in root.iterdir() if p.is_dir()])
        for name, (phase, case, omit) in zip(names, items, strict=True):
            out = root/name
            result = review.inspect(out, bind, phase, case, omit, tools["avx2"])
            t = read(out/"trace.json")
            if environment is None:
                environment = t["env"]
            require(t["abi"] == arch+"-linux-gnu", "wrong ABI")
            key = (t["pid"], t["ticks"])
            require(t["env"] == environment and t["cwd"] == tools["cwd"] and key not in pids
                    and last < t["start"], "reused process, overlapping sessions or environment drift")
            mapped = {p: f["sha256"] for p, f in t["maps"]["files"].items()}
            group = (stage, case in calibration.MODES)
            require(mapped == per_stage.setdefault(group, mapped), "runtime dependencies changed")
            pids.add(key)
            last = t["finish"]
            if case == "sharp" and phase == "F1":
                main[stage] = t
            if case in calibration.MODES:
                outputs = [] if case == "zero" else ["planes"]
            else:
                outputs = ["stdout"] if case == "version" else ["webp", "rgba"]
            for kind in outputs:
                data = (out/kind).read_bytes()
                if kind == "rgba":
                    require(len(data) == (32 if case == "small" else 100), "decoded length")
                    result["rgba"] = digest(out/kind)
                label = ("direct" if case == "options" else case, kind)
                planes = compare.YUV_4X2 if case in ("direct", "options") else ()
                compare.equal(result["id"] + "/" + kind, reference.setdefault(label, data), data,
                              planes=planes)
            results.append(result)
    require(reference["sharp", "webp"] != reference["off", "webp"], "insensitive fixture")
    for direct in (False, True):
        original = per_stage["A", direct]
        require(original == per_stage["rollback", direct] == per_stage["calibration", direct],
                "rollback dependencies changed")
        for path, sha in original.items():
            if Path(path).name != LIB:
                require(per_stage["B", direct].get(path) == sha, "existing dependency changed")
    for stage, other in (("A", "B"), ("B", "A"), ("rollback", "B")):
        controls(bindings[stage], bindings[other], main[stage])
    summary = [r for r in results if r["id"].endswith(("-F1-sharp", "-F2-sharp"))]
    require(len(summary) == 6, "missing main request")
    extra = {p: sha for p, sha in per_stage["B", False].items()
             if p not in per_stage["A", False]}
    return dict(scope=tools["scope"], machine=arch, additional_mappings=extra, commit=tools["commit"], manifest=manifest,
                baseline=check_baseline(work/"baseline"), selection=selection,
                platform=tools["glibc"], avx2=tools["avx2"],
                consumers={key: f["sha256"] for key, f in bindings["A"]["files"].items()
                           if key != "lib"}, comparisons=compare.checks(), primary=summary,
                requests=results)


def match(report, replay):
    require(report == replay, "report differs from replay")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    work = args.directory.resolve()
    recomputed = compute(work)
    # The first report isn't an input to computation.
    report = read(work/"report.json")
    match(report, recomputed)
    reject("report differs from replay", match, dict(report, primary=[]), recomputed)
    if args.output:
        write(args.output, recomputed)
        require(digest(args.output) == digest(work/"report.json"), "serialization mismatch")
    print(f"Verified {len(recomputed['requests'])} runs, 6/6 identical main outputs",
          digest(work/"report.json"))


if __name__ == "__main__":
    main()

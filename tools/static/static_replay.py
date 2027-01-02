#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Recompute the M1 static verdict using sealed files only. No link, exec or encode."""
import argparse
from collections import Counter
from pathlib import Path
import re
import sys
import uuid

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path[:0] = [str(HERE), str(HERE.parent/"d1")]

import capture
import compare
import replay as d1
import review
import s_link as link
import s_trace as trace
from review import read, reject
from upstream import digest, inventory, require, write

DIRS = ("d1", "inputs", "link", "links", "controls", "runs", "tools")
STAGES = ("A", "B", "rollback")


def evidence(work):
    return {**{k: inventory(work/k) for k in DIRS},
            **{k: [(work/k).stat().st_size, digest(work/k)] for k in ("spec.json", "inputs-decoder.json")}}


def seal(work):
    for folder in DIRS:
        for path in (work/folder).rglob("*"):
            if path.is_file() and not path.is_symlink():
                path.chmod(path.stat().st_mode & 0o555)
    write(work/"manifest.json", evidence(work))
    write(work/"seal.json", dict(sha256=digest(work/"manifest.json")))


def check_spec(work):
    require(digest(work/"manifest.json") == read(work/"seal.json")["sha256"], "manifest checksum")
    require(evidence(work) == read(work/"manifest.json"), "missing or altered raw evidence")
    spec = read(work/"spec.json")
    require(spec["rules"] == "v0.7-M1-S/2" and spec["machine"]["machine"] in ("x86_64", "aarch64") and
            spec["machine"]["system"] == "Linux" and spec["glibc"].startswith("glibc ") and
            spec["avx2"] == ("avx2" in spec["cpu"].split()), "target platform")
    require(spec["programs"]["gdb"]["path"] == spec["debugger"][0] and
            spec["programs"]["cc"]["path"] == link.COMPILE[0] and
            "GNU ld" in spec["programs"]["ld"]["version"], "toolchain")
    compile_record = read(work/"inputs/compile.json")
    require(compile_record["argv"] == link.COMPILE and compile_record["status"] == 0 and
            compile_record["env"] == spec["env"] and compile_record["cwd"] == spec["cwd"]+"/link",
            "WebP object compilation")
    require(spec["scripts"] == inventory(work/"tools"), "frozen tools")
    for name, (_, sha) in spec["scripts"].items():
        require(digest(HERE.parent/name) == sha, "tool mismatch " + name)
    prior = work/"d1"
    parent = d1.compute(prior)
    d1.match(read(prior/"report.json"), parent)
    d1.match(read(prior/"replay.json"), parent)
    require(spec["machine"]["machine"] == parent["machine"], "wrong D1 architecture")
    require(spec["sdk"] == parent["selection"]["archive"] and
            spec["build_id"] == parent["selection"]["build_id"] and
            spec["candidate"] == parent["commit"] and spec["source"] == parent["manifest"],
            "wrong SDK build")
    installed = read(prior/"upstream/static/install.json")
    require(inventory(prior/"static") == installed, "upstream static installation")
    for name in (link.WEBP, link.SHARP):
        require(digest(prior/"upstream"/name) == installed["lib/"+name][1] ==
                digest(work/"link"/name), "upstream archive " + name)
    require(spec["webp"] == digest(work/"link"/link.WEBP) and
            spec["providers"] == {"A": digest(prior/"static/lib"/link.SHARP),
                                  "B": digest(prior/"candidate/sdk/lib"/link.SHARP)} and
            spec["providers"]["A"] != spec["providers"]["B"], "provider hashes")
    require(spec["inputs"] == inventory(work/"inputs") and
            spec["objects"] == {w: digest(work/"link"/(w+".o")) for w in link.CLIENTS}
            and spec["objects"]["client"] == digest(prior/"upstream/client.o"), "client input")
    require(spec["pictures"] == {p.name: digest(p) for p in (work/"inputs").glob("*.rgba")}
            and all(spec["pictures"][name] == digest(prior/"upstream"/name)
                    for name in ("4x2.rgba", "5x5.rgba")), "fixture identity")
    require(spec["schedule"] == {stage: trace.schedule(stage) for stage in STAGES}
            and spec["expected"] == trace.WEBP_CASES and not spec["response_files"], "case list")
    decoder = read(work/"inputs-decoder.json")
    require(decoder["version"] == 0x010600 and decoder["sha256"] ==
            decoder["dependencies"][decoder["path"]] ==
            digest(prior/"dynamic/lib/libwebpdecoder.so.3"), "frozen decoder")
    return spec


def verify_links(work, spec):
    webp, supplies, analysis = link.check_inputs(work)
    require(read(work/"inputs/archive-comparison.json") == analysis, "archive comparison")
    targets, grades = {"A": {}, "B": {}}, {}
    for who in link.CLIENTS:
        proofs = []
        for stage in ("A", "B"):
            folder = work/"links"/stage/who
            checked = link.verify(work, spec, stage, who, webp | supplies[stage])
            require(checked[0] == read(folder/"binding.json"), "member binding")
            require(checked[0]["exe"]["path"] == f'{spec["cwd"]}/links/{stage}/{who}/{who}',
                    "formal output location")
            targets[stage][who] = checked
            proofs.append(read(folder/"proof.json"))
        a, b = proofs
        # Both complete commands, working directories and environments were
        # checked against the same pre-link recipe by link.verify.
        require(a["system"] == b["system"] and a["inputs"] | {link.SHARP: spec["providers"]["B"]}
                == b["inputs"] and a["exe"]["sha256"] != b["exe"]["sha256"], "S1 input drift")
        original, _, old = targets["A"][who]
        candidate, _, new = targets["B"][who]
        grades[who] = dict(command=spec["commands"][who], added_flags=[],
                           providers={"A": original, "B": candidate},
                           additional_needed=sorted(set(candidate["needed"]) - set(original["needed"])),
                           symbols={k: link.delta(old[k], new[k]) for k in old})
    return targets, grades, analysis


def link_controls(work, spec, targets, reference):
    folder = work/"links"
    names = []
    # These are independently executed jobs, not conclusions inferred from nm.
    for label in ("missing", "omitted", "wrong"):
        directory = folder/label/"webp"
        record = read(directory/"link.json")
        proof = read(directory/"proof.json")
        cmd = link.command("webp")
        inputs = dict(targets["A"]["webp"][0]["inputs"])
        if label == "missing":
            inputs[link.SHARP] = None
        elif label == "omitted":
            cmd.remove(link.SHARP)
            inputs.pop(link.SHARP)
        require(proof["id"] == label+"/webp" and
                record["argv"] == cmd and record["cwd"] == spec["cwd"]+"/link" and
                record["env"] == spec["env"] and proof["inputs"] == inputs and
                proof["link"] == digest(directory/"link.json") and
                proof["status"] == record["status"], "negative link inputs")
        err = (directory/"link.stderr").read_text()
        if label != "wrong":
            require(record["status"] != 0 and not (directory/"webp").exists(), "negative linked")
        if label == "missing":
            require("cannot find libsharpyuv.a" in err and "undefined reference" not in err,
                    "wrong missing-file failure")
        elif label == "omitted":
            names = re.findall(r"undefined reference to .(\w+).", err)
            require(set(names) == link.IMPORTS and link.CSP in err and "cannot find" not in err
                    and "multiple definition" not in err, "wrong unresolved symbols")
        else:
            job = read(work/"controls/wrong.json")
            root = Path(spec["cwd"])
            expected = [str(root/"links/wrong/webp/webp"), "sharp",
                        str(root/"inputs/5x5.rgba"), str(root/"controls/wrong.webp")]
            require(job["argv"] == expected and job["cwd"] == spec["cwd"] and
                    record["status"] == 0 and job["status"] == 0
                    and proof["exe"]["sha256"] == digest(directory/"webp") ==
                    targets["A"]["webp"][0]["exe"]["sha256"], "wrong-provider exercise")
            compare.equal("wrong provider output", reference, (work/"controls/wrong.webp").read_bytes())
            # Only the expected archive changes. Reject before address attribution.
            test = dict(spec, providers={"wrong": spec["providers"]["B"]})
            reject("link input mismatch", link.verify, work, test, label, "webp", {})
    for who in link.CLIENTS:
        a, b = (folder/s/who for s in ("A", "B"))
        bp = read(b/"proof.json")
        reject("wrong link map", link.association, bp, "B", who, b/who, a/"link.map")
        reject("wrong link map", link.association, read(a/"proof.json"), "B", who,
               b/who, a/"link.map")
        formal = (b/who).read_bytes()
        damaged = work/"controls"/(who+".damaged")
        require(damaged.read_bytes() == formal[:-1]+bytes([formal[-1]^1]), "one-byte control")
        reject("nonidentical link copy", link.association, bp, "B", who, b/who, b/"link.map",
               damaged)
    members = targets["B"]["webp"][0]["selected"]
    reject("missing WebP origin", link.sources, "webp", [m for m in members if m.startswith(link.SHARP)])
    reject("wrong consumer", link.association, read(folder/"B/client/proof.json"), "B", "webp",
           folder/"B/webp/webp", folder/"B/webp/link.map")
    require(digest(work/"controls/withdrawn.a") == spec["providers"]["B"], "withdrawn archive")
    return sorted(names)


def phase_control(work, spec, targets, reference):
    binding, spans, _ = targets["B"]["webp"]
    frozen = read(work/"controls/expected.json")
    path = spec["cwd"]+"/controls/webp"
    require(frozen["exe"]["sha256"] == binding["exe"]["sha256"] and frozen["exe"]["path"] == path
            and frozen == dict(binding, exe=frozen["exe"],
                               symbols=[dict(s, path=path) for s in binding["symbols"]]),
            "negative target setup")
    start = 0
    for i, (stage, phase) in enumerate((("B", "F1"), ("A", "F2"))):
        expected = targets[stage]["webp"][0]["exe"]["sha256"]
        shadow = dict(frozen, exe=dict(frozen["exe"], sha256=expected))
        req = trace.request(spec, shadow, "mismatch", i, [phase, "webp", "sharp", ""])
        out = work/"runs"/req["id"]
        t = read(out/"trace.json")
        trace.associate(read(out/"output.json"), req, t, out)
        require(t["maps"]["files"][path]["sha256"] == expected and t["exit"] == 0
                and t["start"] > start and t["id"] == req["id"] and t["argv"] == req["argv"]
                and read(out/"request.json") == req, "wrong phase-control executable")
        start = t["finish"]
        compare.equal("phase mismatch", reference, (out/"webp").read_bytes())
        if phase == "F1":
            trace.inspect(out, req, frozen, spans, spec["avx2"])
        else:
            review.lifecycle(t, phase)
            reject("wrong process image", trace.identity, t, frozen)


def swapped_outputs(work, results):
    records = [work/"runs"/r["id"] for r in results if r["phase"] == "F1"
               and r["case"] in ("sharp", "sharp-repeat") and r["link"] == "B/webp"]
    a, b = records
    for left, right in ((a, b), (b, a)):
        reject("wrong output request", trace.associate, read(left/"output.json"),
               read(right/"request.json"), read(right/"trace.json"), right)


def outputs(work, req, out, result, baseline):
    mode = req["case"]
    if mode == "zero":
        require(result["size"] == 0, "nonempty zero calibration")
        return
    kinds = ["webp", "rgba"] if trace.output(mode) == "webp" else ["planes"]
    for kind in kinds:
        data = (out/kind).read_bytes()
        if kind == "rgba":
            require(len(data) == (32 if mode == "small" else 100), "decoded size")
            result["rgba"] = digest(out/kind)
        if mode in ("alpha", "planes-alpha") and kind != "webp":
            alpha = data[3::4] if kind == "rgba" else data[43:]
            compare.equal("alpha", (work/"inputs/alpha.rgba").read_bytes()[3::4], alpha)
        key = ({"options": "direct", "sharp-repeat": "sharp"}.get(mode, mode), kind)
        layout = ()
        w, h = (4, 2) if "small" in mode else (5, 5)
        if kind == "rgba":
            layout = (("RGBA", w, h, 4*w, 4),)
        elif mode.startswith("planes"):
            cw, ch = (w+1)//2, (h+1)//2
            layout = (("Y", w, h, w, 1), ("U", cw, ch, cw, 1), ("V", cw, ch, cw, 1))
            if "alpha" in mode:
                layout += (("Alpha", w, h, w, 1),)
        elif key[0] == "direct":
            layout = compare.YUV_4X2
        compare.equal(req["id"]+"/"+kind, baseline.setdefault(key, data), data, planes=layout)


def compute(work):
    spec = check_spec(work)
    targets, grades, analysis = verify_links(work, spec)
    results, primary, baseline, sessions, processes, deps = [], [], {}, {}, set(), {}
    last = 0
    env = None
    require({p.name for p in (work/"runs").iterdir()} == {*STAGES, "mismatch"}, "stage set")
    for stage in STAGES:
        provider = "B" if stage == "B" else "A"
        items = spec["schedule"][stage]
        root = work/"runs"/stage
        ids = [capture.run_name(i, phase, mode, omit)
               for i, (phase, who, mode, omit) in enumerate(items)]
        compare.requests(ids, [p.name for p in root.iterdir()])
        for i, item in enumerate(items):
            phase, who, mode, _ = item
            binding, spans, _ = targets[provider][who]
            req = trace.request(spec, binding, stage, i, item)
            out = work/"runs"/req["id"]
            t = read(out/"trace.json")
            key = (t["pid"], t["ticks"])
            if env is None:
                env = (t["env"], t["backend"], t["python"])
            require((t["env"], t["backend"], t["python"]) == env and
                    t["backend"] in spec["programs"]["gdb"]["version"] and
                    last < t["start"] and key not in processes,
                    "session overlap or environment drift")
            processes.add(key)
            last = t["finish"]
            result = trace.inspect(out, req, binding, spans, spec["avx2"])
            if phase == "F0" and mode == "one":
                other = "B" if provider == "A" else "A"
                reject("wrong process image", trace.identity, t, targets[other][who][0])
            mapped = {p: v["sha256"] for p, v in t["maps"]["files"].items() if p != t["exe"]}
            require(mapped == deps.setdefault(binding["link"], mapped) and
                    set(binding["needed"]) <= {Path(p).name for p in mapped}, "system library drift")
            outputs(work, req, out, result, baseline)
            if mode == "sharp" and phase in ("F1", "F2"):
                primary.append(result)
                if phase == "F1":
                    sessions[stage] = t
            results.append(result)
    require(len(primary) == 6 and baseline["sharp","webp"] != baseline["off","webp"],
            "main case or sensitivity missing")
    for stage, other in (("A", "B"), ("B", "A"), ("rollback", "B")):
        t = sessions[stage]
        reject("wrong process image", trace.identity, t, targets[other]["webp"][0])
        number, = [c["bp"] for c in t["changes"] if c.get("fn") == link.ENCODE and c["kind"] == "entry"]
        partial = [c for c in t["changes"] if c["action"] != "delete" or c["bp"] != number]
        reject(f"unreleased probes [{number}]", review.lifecycle, dict(t, changes=partial), "F1")
    reference = baseline["sharp","webp"]
    for who, grade in grades.items():
        a, b = (deps[s+"/"+who] for s in ("A", "B"))
        require(all(a[name] == b[name] for name in a.keys() & b.keys()), "system file mismatch")
        grade["additional_mappings"] = sorted(b.keys() - a.keys())
        grade["removed_mappings"] = sorted(a.keys() - b.keys())
    swapped_outputs(work, results)
    missing = link_controls(work, spec, targets, reference)
    phase_control(work, spec, targets, reference)
    return dict(scope=spec["scope"], application="S1", S2="not needed",
                direct_C="same command, independent of WebP grade", build_id=spec["build_id"],
                candidate=spec["candidate"], sdk=spec["sdk"], glibc=spec["glibc"], avx2=spec["avx2"],
                spec=digest(work/"spec.json"), manifest=digest(work/"manifest.json"),
                archives=spec["providers"], libwebp=spec["webp"], objects=spec["objects"],
                webp_members=analysis["webp_members"], collisions=analysis["strong_collisions"],
                links=grades, mappings=deps, omitted_archive_symbols=missing, comparisons=compare.checks(),
                counts=dict(Counter(r["phase"] for r in results)),
                controls=["missing archive", "omitted archive", "wrong provider", "wrong link map",
                          "nonidentical link copy", "missing WebP origin", "wrong consumer",
                          "wrong process image", "unreleased probes", "wrong output request"],
                primary=primary, requests=results)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--receipt", type=Path, help="write a separate comparison receipt")
    args = parser.parse_args()
    if args.receipt and not args.output:
        parser.error("--receipt requires --output")
    work = args.work.resolve()
    result = compute(work)
    # The initial verdict becomes available only after all checks are rerun.
    first = read(work/"report.json")
    d1.match(first, result)
    reject("report differs from replay", d1.match, dict(first, application="S2"), result)
    if args.output:
        write(args.output, result)
        require(digest(args.output) == digest(work/"report.json"), "replay byte mismatch")
        if args.receipt:
            write(args.receipt, dict(id=uuid.uuid4().hex, manifest=result["manifest"],
                  first=digest(work/"report.json"), replay=digest(args.output), differences=[],
                  python=sys.version, interpreter=digest(sys.executable), tool=digest(__file__)))
    print(result["application"], result["counts"], "report", digest(work/"report.json"))


if __name__ == "__main__":
    main()

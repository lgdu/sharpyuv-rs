# SPDX-License-Identifier: BSD-3-Clause
"""Fail-closed checks shared by live acceptance and offline replay."""
import json
from collections import defaultdict
from pathlib import Path

import calibration as cal
import capture
from upstream import LIB, digest, require

ENCODE = "WebPEncode"
VERSION = "SharpYuvGetVersion"
GET = "SharpYuvGetConversionMatrix"


def read(path):
    return json.loads(path.read_bytes())


def reject(reason, func, *args):
    try:
        func(*args)
    except ValueError as exc:
        require(str(exc) == reason, f"wrong rejection: {exc} (wanted {reason})")
        return
    raise ValueError(f"negative control accepted: {reason}")


def identity(t, binding, direct):
    files = t["maps"]["files"]
    keys = ["client" if direct else "cwebp", "lib"]
    if not direct:
        keys.append("webp")
    for key in keys:
        expected = binding["files"][key]
        path = expected["path"]
        f = files.get(path, {})
        require(all(f.get(k) == v for k, v in expected.items()), "identity " + key)
        if key == keys[0]:
            require(t["exe"] == path, "consumer type")
        # Reconcile the saved /proc data as well as the observer's file hashes.
        code = []
        for line in t["maps"]["raw"].splitlines():
            data = line.split(None, 5)
            if len(data) == 6 and data[5] == path and "x" in data[1]:
                require(int(data[4]) == f["inode"] and
                        [int(i, 16) for i in data[3].split(":")] == f["dev"], "mapped inode")
                code.append([int(i, 16) for i in data[0].split("-")] + [int(data[2], 16)])
        require(code and code == f["code"], "executable mapping " + key)
    for stem, present in (("libwebp.so", not direct), ("libsharpyuv.so", True)):
        require(sum(Path(x).name.startswith(stem) for x in files) == int(present),
                "mapping count " + stem)


def cleared(state):
    require(not state["probes"] and " breakpoint " not in state["raw"], "live probe")


def lifecycle(t, phase, residue=False):
    names = ["before", "ready", "stopped", "cleared", "after"]
    if residue:
        names[3:3] = ["deny-F2", "deny-F3"]
    require([s["label"] for s in t["states"]] == names, "missing debugger state")
    states = {s["label"]: s for s in t["states"]}
    times = [t["start"], *[s["ns"] for s in t["states"]], t["finish"]]
    require(times == sorted(times) and states["ready"]["ns"] < t["resume"] <
            t["stop"] < states["stopped"]["ns"], "probe time range")
    for name in ("before", "cleared", "after"):
        cleared(states[name])
    if phase == "F2":
        for s in t["states"]:
            cleared(s)
        require(not t["backend_changes"] and not t["changes"] and not t["events"],
                "F2 has instrumentation")
        return {}
    entries, active = {}, {}
    previous = t["start"]
    for change in t["changes"]:
        n, addr, ns = change["bp"], change["addr"], change["ns"]
        require(previous <= ns <= t["finish"], "probe lifecycle order")
        previous = ns
        if change["action"] == "add":
            require(n not in active, "duplicate probe")
            active[n] = addr
            if change["kind"] == "entry":
                require(ns <= states["ready"]["ns"] and change["fn"] not in entries,
                        "late or duplicate binding")
                entries[change["fn"]] = addr
            else:
                require(change["kind"] == "return" and t["resume"] < ns < t["stop"],
                        "return binding")
        else:
            require(change["action"] == "delete" and active.pop(n, None) == addr and
                    states["stopped"]["ns"] < ns < states["cleared"]["ns"], "probe deletion")
    require(not active, "unreleased probes " + str(sorted(active)))
    for name in names[1:-2]:
        expected = [[c["bp"], c["addr"], True] for c in t["changes"]
                    if c["action"] == "add" and c["ns"] <= states[name]["ns"]]
        require(states[name]["probes"] == expected, "backend binding mismatch")
        if name.startswith("deny-"):
            reject("live probe", cleared, states[name])
    return entries


def scope(t, symbols, entries):
    expected = {}
    for sym in symbols:
        f = t["maps"]["files"][sym["path"]]
        addr, = [lo + sym["offset"] - off for lo, hi, off in f["code"]
                 if off <= sym["offset"] < off + hi - lo]
        expected[sym["fn"]] = addr
        if "special" in sym:
            require(t.get("special") == addr + sym["special"], "special init address")
    if ENCODE in expected and t["argv"][1:] != ["-version"]:
        require(ENCODE in entries and any(e["fn"] == ENCODE for e in t["events"]),
                "missing WebPEncode control")
    require(entries == expected, "incomplete conversion coverage")


def return_adjustment(t):
    return {"aarch64-linux-gnu": 0, "x86_64-linux-gnu": 8}[t["abi"]]


def paired(t, entries):
    stack = defaultdict(list)
    pairs = defaultdict(list)
    bound = {c["addr"]: c["ns"] for c in t["changes"]
             if c["action"] == "add" and c["kind"] == "return"}
    previous = t["resume"]
    for e in t["events"]:
        fn, pc, tid = e["fn"], e["pc"], e["tid"]
        require(previous <= e["ns"] < t["stop"], "event time")
        previous = e["ns"]
        frames = stack[tid]
        if e["kind"] == "return":
            require(frames, "orphan return")
            call = frames.pop()
            require(call["fn"] == fn and call["ret"] == pc and call["sp"] + return_adjustment(t) == e["sp"]
                    and pc in bound and bound[pc] <= e["ns"], "return pairing")
            pairs[fn].append((call, e))
            continue
        require(pc == entries.get(fn), "event address")
        owner, = [Path(path).name for path, f in t["maps"]["files"].items()
                  if any(lo <= e["ret"] < hi for lo, hi, _ in f["code"])]
        require(owner == e["caller"], "caller address")
        if fn in capture.KERNELS:
            require(e["kind"] == "kernel" and frames and
                    frames[-1]["fn"] in (cal.CONVERT, cal.OPTIONS), "unattributed kernel")
            continue
        require(e["kind"] == "enter", "event type")
        if fn == cal.INIT:
            value, = e["args"]
            if owner == LIB:
                require(value and value == t.get("special") and e["init"] == "preserve",
                        "internal init")
            else:
                require(e["init"] == ("callback" if value else "disable"), "external init")
        frames.append(e)
    require(not any(stack.values()), "missing return")
    return pairs


def kernels(t, pairs, case, rust, avx2):
    outer = sorted([p for fn in (cal.CONVERT, cal.OPTIONS) for p in pairs[fn]
                    if p[0]["caller"] != LIB], key=lambda p: p[0]["ns"])
    arm = t["abi"] == "aarch64-linux-gnu"
    policies = cal.policies(case, arm) if case in cal.MODES else [
        "disabled" if case == "noasm" else "native"] * len(outer)
    results = {}
    for (start, end), policy in zip(outer, policies, strict=True):
        expected = capture.expected_kernel(arm, rust, policy, avx2)
        actual = {capture.KERNELS[e["fn"]] for e in t["events"] if e["kind"] == "kernel"
                  and e["tid"] == start["tid"] and start["ns"] < e["ns"] < end["ns"]}
        require(actual == ({expected} if end["result"] else set()),
                f"kernel mismatch for {policy}: {actual}, expected {expected}")
        if actual:
            results[policy] = expected
    return results


def count(actual, expected):
    require(actual == expected, "conversion count")


def encoding(t, pairs, case):
    require(all(e["tid"] == t["pid"] for e in t["events"]), "cwebp thread")
    if case == "version":
        require(len(pairs[VERSION]) == 1 and pairs[VERSION][0][1]["result"] == 0x40002
                and not pairs[ENCODE] and not pairs[cal.CONVERT], "version query")
        return {"version": "0.4.2"}
    require(len(pairs[ENCODE]) == 1, "WebPEncode count")
    start, end = pairs[ENCODE][0]
    require(start["caller"] == "cwebp" and end["result"] == 1 and
            t["events"][0] == start and t["events"][-1] == end, "WebPEncode interval")
    expected = int(case in ("sharp", "noasm"))
    n = len(pairs[cal.CONVERT])
    count(n, expected)
    require(len(pairs[GET]) == expected and len(pairs[cal.OPTIONS]) <= expected,
            "matrix or delegation count")
    external = [p for p in pairs[cal.INIT] if p[0]["caller"] != LIB]
    require(len(external) == expected, "init count")
    if expected:
        init, init_return = external[0]
        get, matrix = pairs[GET][0]
        call, result = pairs[cal.CONVERT][0]
        require(init["caller"] == get["caller"] == call["caller"] and
                init["caller"].startswith("libwebp.so.") and
                init_return["ns"] < get["ns"] < matrix["ns"] < call["ns"], "encoding origin")
        require(init["init"] == ("disable" if case == "noasm" else "callback"), "noasm policy")
        if case != "noasm":
            callback, = init["args"]
            require(any(lo <= callback < hi for p, f in t["maps"]["files"].items()
                        if Path(p).name == init["caller"] for lo, hi, _ in f["code"]),
                    "CPU callback origin")
        args = call["args"]
        require(result["result"] == 1 and get["args"] == [0] and matrix["result"] == args[-1]
                and call["matrix"] == cal.WEBP and args[3:6] == [4, 20, 8] and
                args[12:15] == [8, 5, 5] and args[7:12:2] == [5, 3, 3], "conversion ABI")
        for inner, ret in pairs[cal.OPTIONS]:
            require(inner["caller"] == LIB and inner["transfer"] == 13 and ret["result"] == 1
                    and inner["matrix"] == cal.WEBP, "sRGB delegation")
    return {"WebPEncode": len(pairs[ENCODE]), cal.CONVERT: n}


def inspect(out, binding, phase, case, omit, avx2):
    request, t = read(out/"request.json"), read(out/"trace.json")
    direct = case in cal.MODES
    arm = t["abi"] == "aarch64-linux-gnu"
    symbols = binding["sharp"] + ([] if direct else binding["encode"])
    require(request["id"] == t["id"] == binding["stage"] + "/" + out.name
            and request["binding"] == digest(out.parent/"binding.json")
            and request["symbols"] == symbols and request["case"] == case and
            request["phase"] == phase and request["omit"] == omit, "request binding")
    cwd = Path(request["cwd"])
    original = cwd / "runs" / request["id"]
    require(request["argv"] == t["argv"] == capture.argv(cwd, case, original)
            and t["cwd"] == str(cwd) and t["exit"] == 0 and t["pid"] > 0 and t["ticks"] > 0
            and not any(v.startswith(("LD_", "GLIBC_TUNABLES=")) for v in t["env"]),
            "execution identity")
    require(t["event_count"] == len(t["events"]), "incomplete trace")
    identity(t, binding, direct)
    entries = lifecycle(t, phase, omit == "residue")
    result = {"id": t["id"], "pid": t["pid"], "start_ticks": t["ticks"],
              "library": binding["files"]["lib"]["sha256"]}
    stdout = (out/"stdout").read_bytes()
    data = out/("planes" if direct else "stdout" if case == "version" else "webp")
    payload = data.read_bytes()
    if case == "version":
        require(b"1.6.0" in stdout and b"0.4.2" in stdout, "version output")
    elif not direct:
        require(len(payload) > 20 and payload[:4] == b"RIFF" and payload[8:12] == b"WEBP"
                and int.from_bytes(payload[4:8], "little")+8 == len(payload), "invalid WebP")
    result.update(output=digest(data), size=len(payload))
    if omit in ("all", "convert"):
        reason = "missing WebPEncode control" if omit == "all" else "incomplete conversion coverage"
        if omit == "all":
            require(not t["events"] and not entries, "unexpected bindings in omission control")
        else:
            require(cal.CONVERT not in entries and cal.OPTIONS not in entries and
                    set(entries) == {s["fn"] for s in symbols} - {cal.CONVERT, cal.OPTIONS},
                    "wrong partial omission")
            # The surviving control must be a real successful encode even
            # though the missing coverage rules out a conversion count.
            pairs = paired(t, entries)
            require(len(pairs[ENCODE]) == 1, "omission control count")
            start, end = pairs[ENCODE][0]
            require(start["caller"] == "cwebp" and start["tid"] == t["pid"] and
                    end["result"] == 1, "omission control failed")
        reject(reason, scope, t, symbols, entries)
        return dict(result, rejected=reason, conversions="unknown")
    if direct:
        result["caller"] = cal.validate(case, stdout, payload,
                                        t["events"] if phase != "F2" else None, arm)
    if phase == "F2":
        return dict(result, cleared=True)
    scope(t, symbols, entries)
    pairs = paired(t, entries)
    if direct:
        result["negatives"] = cal.negatives(case, stdout, payload, t["events"], arm)
        if case == "policy" and binding["stage"] != "B":
            require("false-restore" in result["negatives"], "missing preserve control")
        if case in ("direct", "options"):
            reject("conversion count", count, result["caller"]["calls"], 0)
    else:
        result.update(encoding(t, pairs, case))
        if case in ("small", "noasm"):
            reject("conversion count", count, result[cal.CONVERT], int(case == "small"))
    result["kernels"] = kernels(t, pairs, case, binding["stage"] == "B", avx2)
    return result

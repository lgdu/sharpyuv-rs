# SPDX-License-Identifier: BSD-3-Clause
"""Static targets share one ELF. Attribute callers using the actual input sections."""
from collections import defaultdict
from functools import lru_cache
import os
from pathlib import Path
import shutil
import subprocess

import calibration as cal
import capture
import review
from review import read, reject
from s_link import CSP, ENCODE, EXPLICIT, SHARP, WEBP, owner
from upstream import digest, require, write

# "ready" has a complete YUV420 image, even though Sharp remains enabled.
WEBP_CASES = {"sharp": 1, "ready": 0, "sharp-repeat": 1, "small": 0,
              "off": 0, "compat": 1, "lossless": 0, "alpha": 1,
              "planes": 1, "planes-small": 0, "planes-alpha": 1}
DIRECT = ("direct", "options", "policy")


def schedule(stage):
    before = cal.F0 if stage != "rollback" else ("one",)
    runs = [["F0", "client", mode, ""] for mode in before]
    runs.append(["F0", "webp", "sharp", "residue"])
    for phase in ("F1", "F2"):
        for who, cases in (("webp", WEBP_CASES), ("client", DIRECT)):
            runs += [[phase, who, mode, ""] for mode in cases]
    return runs


def picture(mode):
    if "small" in mode or mode in cal.MODES:
        return "4x2.rgba"
    return "alpha.rgba" if "alpha" in mode else "5x5.rgba"


def output(mode):
    return "planes" if mode in cal.MODES or mode.startswith("planes") else "webp"


def request(spec, binding, stage, index, item):
    phase, who, mode, omit = item
    run_id = stage + "/" + capture.run_name(index, phase, mode, omit)
    root = Path(spec["cwd"])
    entry = EXPLICIT if mode.startswith("planes") else ENCODE
    symbols = [s for s in binding["symbols"] if s["fn"] not in (ENCODE, EXPLICIT) or s["fn"] == entry]
    args = [binding["exe"]["path"], mode, str(root/"inputs"/picture(mode)),
            str(root/"runs"/run_id/output(mode))]
    f0 = [stage + "/" + capture.run_name(i, p, case, missing)
          for i, (p, consumer, case, missing) in enumerate(spec["schedule"].get(stage, []))
          if p == "F0" and i < index and (consumer == who or consumer == "client")]
    return dict(id=run_id, arch=spec["machine"]["machine"], phase=phase, who=who, case=mode, omit=omit, symbols=symbols,
                kernels=list(capture.KERNELS), argv=args, cwd=str(root),
                link=binding["link"], map=binding["map"], exe=binding["exe"]["sha256"],
                input=spec["pictures"][picture(mode)], sdk=spec["sdk"], rules=spec["scripts"],
                calibration=f0, build_id=spec["build_id"], debugger=spec["debugger"])


def debugger():
    args = [shutil.which("gdb"), "-nx", "-batch", "-iex", "set auto-load off",
            "-iex", "set debuginfod enabled off"]
    if os.getenv("GDB_DATA_DIRECTORY"):
        args.append("--data-directory="+os.environ["GDB_DATA_DIRECTORY"])
    return args


def observer(req):
    root = Path(req["cwd"])
    directory = root/"runs"/req["id"]
    return req["debugger"] + ["-ex", f"python out = {str(directory)!r}",
                              "-x", str(root/"tools/d1/observe.py"), req["argv"][0]]


def receipt(req, t, out):
    return dict(id=req["id"], pid=t["pid"], ticks=t["ticks"], argv=t["argv"],
                input=req["input"], link=req["link"], trace=digest(out/"trace.json"),
                request=digest(out/"request.json"), stdout=digest(out/"stdout"),
                payload=digest(out/output(req["case"])))


def associate(record, req, t, out):
    require(record == receipt(req, t, out), "wrong output request")


def collect(work, req):
    out = work/"runs"/req["id"]
    out.mkdir(parents=True)
    write(out/"request.json", req)
    exe = req["argv"][0]
    require(digest(exe) == req["exe"], "program changed before execution")
    env = dict(capture.ENV)
    if os.getenv("LD_LIBRARY_PATH"):
        env["LD_LIBRARY_PATH"] = os.environ["LD_LIBRARY_PATH"]  # unset in inferior
    cmd = observer(req)
    with (out/"debugger.log").open("x") as log:
        status = subprocess.run(cmd, cwd=work, env=env, stdout=log, stderr=log, timeout=360)
    write(out/"debugger.json", dict(argv=cmd, status=status.returncode))
    require(status.returncode == 0 and (out/"trace.json").exists(),
            f"insufficient observation evidence in {out}")
    write(out/"output.json", receipt(req, read(out/"trace.json"), out))
    return out


def identity(t, binding):
    exe = binding["exe"]
    path = exe["path"]
    files = t["maps"]["files"]
    require(t["exe"] == path and path in files and
            all(files[path][k] == v for k, v in exe.items()), "wrong process image")
    require(not any(Path(p).name.startswith(("libsharpyuv.so", "libwebp.so")) for p in files),
            "dynamic WebP or SharpYUV mapping")
    code = []
    for line in t["maps"]["raw"].splitlines():
        fields = line.split(None, 5)
        if len(fields) != 6:
            continue
        region, flags, offset, dev, ino, name = fields
        require(not Path(name).name.startswith(("libsharpyuv.so", "libwebp.so")), "shared mapping")
        if name == path and "x" in flags:
            require(int(ino) == exe["inode"] and [int(v, 16) for v in dev.split(":")] == exe["dev"],
                    "executable inode")
            code.append([*(int(i, 16) for i in region.split("-")), int(offset, 16)])
    require(code and code == files[path]["code"], "executable code segment")


def calls(t, entries, symbols, spans):
    # PIE load bias is per process. Every entry offset is independently checked
    # against the ELF PT_LOAD segment in review.scope before correlating returns.
    bias, = {entries[s["fn"]] - s["va"] for s in symbols}
    members = {s["fn"]: s["member"] for s in symbols}
    where = lru_cache(None)(lambda addr: owner(spans, addr - bias))
    sites = {c["addr"]: c["ns"] for c in t["changes"]
             if c["action"] == "add" and c["kind"] == "return"}
    queues, pairs = defaultdict(list), defaultdict(list)
    resolved = []
    previous = t["resume"]
    for raw in t["events"]:
        e = dict(raw)
        fn, pc, tid = e["fn"], e["pc"], e["tid"]
        stack = queues[tid]
        require(previous <= e["ns"] < t["stop"], "event timestamp")
        previous = e["ns"]
        if e["kind"] == "return":
            require(stack, "orphan return")
            call = stack.pop()
            require(call["fn"] == fn and call["ret"] == pc and call["sp"] + review.return_adjustment(t) == e["sp"]
                    and pc in sites and sites[pc] <= e["ns"], "return pairing")
            pairs[fn].append((call, e))
        else:
            require(entries.get(fn) == pc and where(pc) == members[fn], "entry outside member")
            require(e["caller"] == Path(t["exe"]).name, "caller outside executable")
            # Keep the raw file name in trace.json. The C calibrator needs the
            # caller's object name to distinguish delegation from a new request.
            e["caller"] = where(e["ret"] - 1)
            if fn in capture.KERNELS:
                require(e["kind"] == "kernel" and stack and
                        stack[-1]["fn"] in (cal.CONVERT, cal.OPTIONS), "kernel outside conversion")
            else:
                require(e["kind"] == "enter", "event direction")
                if fn == cal.INIT:
                    arg, = e["args"]
                    if e["caller"].startswith(SHARP):
                        require(arg and arg == t.get("special") and e["init"] == "preserve",
                                "internal preserve address")
                    else:
                        require(e["init"] == ("callback" if arg else "disable"), "init origin")
                        if arg:
                            expected = "client.o" if e["caller"] == "client.o" else WEBP+"(cpu.c.o)"
                            require(where(arg) == expected, "callback member")
                stack.append(e)
        resolved.append(e)
    require(not any(queues.values()), "incomplete pair")
    return pairs, resolved, bias


def dispatch(events, pairs, mode, rust, avx2, arm):
    outer = sorted([p for fn in (cal.CONVERT, cal.OPTIONS) for p in pairs[fn]
                    if not p[0]["caller"].startswith(SHARP)], key=lambda p: p[0]["ns"])
    policies = cal.policies(mode, arm) if mode in cal.MODES else ["native"]*WEBP_CASES[mode]
    require(len(outer) == len(policies), "outer count")
    result = {}
    for (start, end), policy in zip(outer, policies, strict=True):
        actual = {capture.KERNELS[e["fn"]] for e in events if e["kind"] == "kernel"
                  and e["tid"] == start["tid"] and start["ns"] < e["ns"] < end["ns"]}
        expected = capture.expected_kernel(arm, rust, policy, avx2)
        require(actual == ({expected} if end["result"] else set()), "dispatch policy")
        if actual:
            result[policy] = expected
    return result


def webp_output(out, mode, payload):
    log = read(out/"stdout")
    w, h = (4, 2) if "small" in mode else (5, 5)
    config = dict(mode=mode, width=w, height=h, quality=75, method=4, threads=0, exact=0,
                  sharp=int(mode not in ("off", "compat")), preprocessing=4 if mode == "compat" else 0,
                  lossless=int(mode == "lossless"), argb=int(mode != "ready"),
                  result=1, error=0, bytes=len(payload))
    require(all(log[k] == v for k, v in config.items()) and log["pixels"], "WebP caller")
    if mode.startswith("planes"):
        length = w*h + 2*((w+1)//2)*((h+1)//2)
        require(all(log["planes"][:6:2]) and bool(log["planes"][6]) == ("alpha" in mode),
                "missing explicit plane")
        require(not log["writer"] and len(payload) == length + (w*h if "alpha" in mode else 0),
                "plane lengths")
    else:
        require(log["writer"] and len(payload) > 20 and payload[:4] == b"RIFF" and
                payload[8:12] == b"WEBP" and int.from_bytes(payload[4:8],"little")+8 == len(payload),
                "invalid WebP output")
    return log


def webp_trace(t, pairs, log, mode):
    entry = EXPLICIT if mode.startswith("planes") else ENCODE
    require(len(pairs[entry]) == 1, "WebP control count")
    first, last = pairs[entry][0]
    require(first["caller"] == "webp.o" and last["result"] == 1 and
            all(e["tid"] == t["pid"] and first["ns"] <= e["ns"] <= last["ns"]
                for e in t["events"]), "WebP request interval")
    if entry == ENCODE:
        require(first["args"] == [log["config"], log["picture"]], "picture identity")
    n = len(pairs[cal.CONVERT])
    review.count(n, WEBP_CASES[mode])
    init = [p for p in pairs[cal.INIT] if not p[0]["caller"].startswith(SHARP)]
    require(len(pairs[review.GET]) == len(init) == n and len(pairs[cal.OPTIONS]) <= n,
            "conversion or delegation count")
    result = {entry: 1, cal.CONVERT: n}
    if n:
        start, end = pairs[cal.CONVERT][0]
        get, matrix = pairs[review.GET][0]
        args = start["args"]
        require(init[0][0]["caller"] == get["caller"] == start["caller"] == CSP and
                init[0][0]["init"] == "callback" and
                init[0][1]["ns"] < get["ns"] < matrix["ns"] < start["ns"], "WebP caller member")
        require(get["args"] == [0] and matrix["result"] == args[-1] and
                start["matrix"] == cal.WEBP and args[:3] == [log["pixels"]+i for i in (2, 1, 0)] and
                args[3:6] == [4, 20, 8] and args[7:12:2] == [5, 3, 3] and
                args[12:15] == [8, 5, 5] and end["result"] == 1, "WebP parameters")
        if entry == EXPLICIT:
            require(args[6:12] == log["planes"][:6], "wrong output planes")
        for inner, ret in pairs[cal.OPTIONS]:
            require(inner["caller"].startswith(SHARP) and inner["transfer"] == 13 and
                    inner["matrix"] == cal.WEBP and ret["result"] == 1, "delegation")
        result.update(convert_pc=start["pc"], control_pc=first["pc"], caller=start["caller"])
    if mode in ("small", "ready"):
        reject("conversion count", review.count, n, 1)
    return result


def inspect(out, req, binding, spans, avx2):
    t = read(out/"trace.json")
    require(req == read(out/"request.json") and req["id"] == t["id"] and
            t["argv"] == req["argv"] and t["cwd"] == req["cwd"], "request identity")
    require(t["pid"] > 0 and t["ticks"] > 0 and t["exit"] == 0 and
            t["event_count"] == len(t["events"]) and
            read(out/"debugger.json") == dict(status=0, argv=observer(req)) and
            t["abi"] == req["arch"]+"-linux-gnu" and t["clock"] == "CLOCK_MONOTONIC" and
            not any(v.startswith(("LD_", "GLIBC_TUNABLES=")) for v in t["env"]), "execution")
    identity(t, binding)
    associate(read(out/"output.json"), req, t, out)
    arm = req["arch"] == "aarch64"
    phase, mode = req["phase"], req["case"]
    entries = review.lifecycle(t, phase, req["omit"] == "residue")
    payload = (out/output(mode)).read_bytes()
    result = dict(id=req["id"], link=binding["link"], pid=t["pid"], ticks=t["ticks"],
                  phase=phase, case=mode, consumer=req["who"], calibration=req["calibration"],
                  exe=req["exe"], map=req["map"], input=req["input"],
                  size=len(payload), output=digest(out/output(mode)))
    events = None
    if phase != "F2":
        review.scope(t, req["symbols"], entries)
        pairs, events, bias = calls(t, entries, req["symbols"], spans)
        result["load_bias"] = bias
    else:
        result["cleared"] = True
    if req["who"] == "client":
        stdout = (out/"stdout").read_bytes()
        result["caller"] = cal.validate(mode, stdout, payload, events, arm)
        if events is not None:
            result["rejections"] = cal.negatives(mode, stdout, payload, events, arm)
            if mode == "policy" and binding["link"].startswith("A/"):
                require("false-restore" in result["rejections"], "missing preserve counterexample")
            if mode in ("direct", "options"):
                reject("conversion count", review.count, result["caller"]["calls"], 0)
    else:
        log = webp_output(out, mode, payload)
        if events is not None:
            result.update(webp_trace(t, pairs, log, mode))
    if events is not None:
        result["kernels"] = dispatch(events, pairs, mode, binding["link"].startswith("B/"), avx2, arm)
    return result

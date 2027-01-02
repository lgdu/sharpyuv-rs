# SPDX-License-Identifier: BSD-3-Clause
"""Run inside GDB. No inferior calls. All-stop mode, Linux x86-64 SysV and AAPCS64."""
import hashlib
import json
import os
from pathlib import Path
import shlex
import struct
import time
import sys

import gdb

clock = time.monotonic_ns
arm = os.uname().machine == "aarch64"
pc_reg, sp_reg, result_reg = ("pc", "sp", "x0") if arm else ("rip", "rsp", "rax")
arg_regs = [f"x{i}" for i in range(8)] if arm else ["rdi", "rsi", "rdx", "rcx", "r8", "r9"]
# The same immutable installation can serve many short-lived processes.
file_cache = {}


def initialize(directory, request):
    global trace, active, targets, hits, frames, cfg, out
    out, cfg = directory, request
    trace = {"id": cfg["id"], "backend": gdb.VERSION, "events": [], "changes": [],
             "states": [], "session": os.getpid(), "start": clock(), "python": sys.version,
             "backend_changes": [], "clock": "CLOCK_MONOTONIC", "abi": os.uname().machine + "-linux-gnu"}
    active = {}
    frames = {}
    targets = {}
    hits = []


def command(cmd):
    return gdb.execute(cmd, to_string=True)


def state(label):
    # Read back the actual debugger state, not a list of requested names.
    probes = []
    for bp in gdb.breakpoints():
        if bp.type == gdb.BP_CATCHPOINT:
            continue
        if bp.type != gdb.BP_BREAKPOINT or bp.thread or bp.condition:
            raise RuntimeError("unexpected debugger filter or probe")
        for loc in bp.locations:
            probes.append([bp.number, int(loc.address), bp.enabled and loc.enabled])
    trace["states"].append(dict(label=label, ns=clock(), probes=probes,
                                raw=command("info breakpoints")))
    return probes


def mappings():
    external = (proc / "maps").read_text()
    root = cfg.get("root", "")
    raw = external.replace(" " + root + "/", " /") if root else external
    files = {}
    for line in raw.splitlines():
        fields = line.split(None, 5)
        if len(fields) != 6 or not fields[5].startswith("/"):
            continue
        region, flags, offset, device, inode, name = fields
        if name not in files:
            path = Path(root + name)
            with path.open("rb") as f:
                s = os.fstat(f.fileno())
                dev = (os.major(s.st_dev), os.minor(s.st_dev))
                if s.st_ino != int(inode) or dev != tuple(int(i, 16) for i in device.split(":")):
                    raise RuntimeError("mapping identity mismatch " + name)
                key = (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns)
                if key not in file_cache:
                    file_cache[key] = hashlib.sha256(f.read()).hexdigest()
                files[name] = dict(path=str(path.resolve()).removeprefix(root), inode=s.st_ino, dev=dev,
                                   sha256=file_cache[key], code=[])
        if "x" in flags:
            start, end = (int(v, 16) for v in region.split("-"))
            files[name]["code"].append([start, end, int(offset, 16)])
    record = {"raw": raw, "files": files, "ns": clock()}
    if root:
        record["external"] = external
    return record


def owner(pc):
    for name, f in trace["maps"]["files"].items():
        if any(start <= pc < end for start, end, _ in f["code"]):
            return Path(name).name
    raise RuntimeError(f"unmapped address {pc:#x}")


def install(addr, fn, kind):
    if addr not in active:
        bp = gdb.Breakpoint(f"*{addr:#x}")
        bp.silent = True
        active[addr] = bp
        trace["changes"].append(dict(action="add", addr=addr, bp=bp.number,
                                     ns=clock(), fn=fn, kind=kind, owner=owner(addr)))


def reg(name):
    return int(gdb.newest_frame().read_register(name)) & ((1 << 64) - 1)


def read(addr, fmt):
    return list(struct.unpack(fmt, inferior.read_memory(addr, struct.calcsize(fmt))))


def arguments(fn, rsp):
    if fn.startswith("SharpYuvConvert"):
        args = [reg(r) for r in arg_regs]
        # AAPCS64 uses x30 as the return address. Its first stack slot is at sp.
        args += read(rsp, "<8Q") if arm else read(rsp + 8, "<10Q")
        for i in (3, 4, 5, 7, 9, 11, 12, 13, 14):
            args[i] = signed(args[i])
        matrix = args[-1]
        extra = {}
        if fn.endswith("WithOptions"):
            matrix, extra["transfer"] = read(matrix, "<Qi")
        return dict(args=args, matrix_ptr=matrix, matrix=read(matrix, "<12i"), **extra)
    if fn == "SharpYuvInit":
        value = reg(arg_regs[0])
        return dict(args=[value], init="disable" if not value else
                    "preserve" if value == trace.get("special") else "callback")
    if fn == "SharpYuvGetConversionMatrix":
        return dict(args=[signed(reg(arg_regs[0]))])
    if fn.startswith("WebPPicture"):
        return dict(args=[reg(arg_regs[0])])
    if fn == "WebPEncode":
        return dict(args=[reg(arg_regs[0]), reg(arg_regs[1])])
    return {}


def signed(v):
    return ((v + 2**31) % 2**32) - 2**31


def record():
    tid = gdb.selected_thread().ptid[1]
    pc, sp = reg(pc_reg), reg(sp_reg)
    stack = frames.setdefault(tid, [])
    # A return site can be shared across threads, calls and tail calls.
    if pc in targets:
        fn = targets[pc]
        ret = reg("x30") if arm else read(sp, "<Q")[0]
        ev = dict(kind="enter", fn=fn, pc=pc, sp=sp, tid=tid, ns=clock(),
                  caller=owner(ret), ret=ret, **arguments(fn, sp))
        if fn in cfg["kernels"]:
            ev["kind"] = "kernel"
            if cfg.get("first_kernel"):
                # Dispatch evidence only, never sum this as a scan count.
                bp = active.pop(pc)
                number = bp.number
                bp.delete()
                trace["changes"].append(dict(action="delete", bp=number, addr=pc, ns=clock()))
        else:
            install(ret, fn, "return")
            stack.append((ret, sp if arm else sp + 8, fn))
        trace["events"].append(ev)
    else:
        if not stack or stack[-1][:2] != (pc, sp):
            raise RuntimeError("unpaired return")
        while stack and stack[-1][:2] == (pc, sp):
            fn = stack.pop()[2]
            value = reg(result_reg)
            if fn in ("SharpYuvInit", "SharpYuvComputeConversionMatrix"):
                value = None
            elif fn != "SharpYuvGetConversionMatrix":
                value = signed(value)
            trace["events"].append(dict(kind="return", fn=fn, pc=pc, sp=sp, tid=tid,
                                        ns=clock(), result=value))


def on_stop(event):
    if isinstance(event, gdb.BreakpointEvent):
        hits.extend(bp.number for bp in event.breakpoints)


def observe():
    global inferior, proc
    command("set pagination off")
    command("set confirm off")
    command("set disable-randomization off")
    command("set breakpoint always-inserted on")
    command("set non-stop off")
    command("unset environment LD_LIBRARY_PATH")
    command("unset environment GDB_DATA_DIRECTORY")
    plain = cfg["phase"] == "F2"
    # Listen to the debugger's breakpoint notifications too. During F2 even
    # an unexpected short-lived user function breakpoint invalidates the run.
    listeners = []
    if plain:
        def watch(action):
            def record_change(bp):
                if bp.visible and bp.type != gdb.BP_CATCHPOINT:
                    trace["backend_changes"].append([clock(), action, bp.number])
            return record_change
        for action in ("created", "modified", "deleted"):
            channel = getattr(gdb.events, "breakpoint_" + action)
            listener = watch(action)
            channel.connect(listener)
            listeners.append((channel, listener))
    state("before")
    # starti stops at exec before the loader. F2 only uses an exit_group
    # syscall catchpoint to retain the short-lived process's file mappings.
    command(("starti " if plain else "start ") + shlex.join(cfg["argv"][1:]) +
            " >" + shlex.quote(str(out/"stdout")) + " 2>" + shlex.quote(str(out/"stderr")))
    inferior = gdb.selected_inferior()
    proc = Path("/proc") / str(inferior.pid)
    trace.update(pid=inferior.pid, ticks=int((proc/"stat").read_text().split()[21]),
                 exe=os.readlink(proc/"exe"), cwd=os.readlink(proc/"cwd"),
                 env=sorted((proc/"environ").read_bytes().decode().split("\0")[:-1]),
                 argv=(proc/"cmdline").read_bytes().decode().split("\0")[:-1])
    if "root" in cfg:
        # D2 runs the original executable in a private, runtime-only root.
        # The observer remains outside. Keep both namespaces for replay.
        root = os.readlink(proc/"root")
        if root != cfg["root"] or not all(trace[k].startswith(root + "/") for k in ("exe", "cwd")):
            raise RuntimeError("wrong execution root")
        trace["external"] = dict(root=root, exe=trace["exe"], cwd=trace["cwd"],
                                 mountinfo=(proc/"mountinfo").read_text())
        for key in ("exe", "cwd"):
            trace[key] = trace[key].removeprefix(root)
    command("catch syscall exit_group")
    end_bp = gdb.breakpoints()[-1]
    if not plain:
        trace["maps"] = mappings()
        for sym in cfg["symbols"]:
            fn = sym["fn"]
            code = trace["maps"]["files"][sym["path"]]["code"]
            addr, = [start + sym["offset"] - off for start, end, off in code
                     if off <= sym["offset"] < off + end - start]
            if sym.get("special"):
                trace["special"] = addr + sym["special"]
            if cfg["omit"] == "all" or (cfg["omit"] == "convert" and
                                        fn.startswith("SharpYuvConvert")):
                continue
            targets[addr] = fn
            install(addr, fn, "entry")
    state("ready")
    gdb.events.stop.connect(on_stop)
    trace["resume"] = clock()
    while True:
        hits.clear()
        command("continue")
        if hits == [end_bp.number]:
            break
        if not hits or plain or reg(pc_reg) not in active:
            raise RuntimeError(f"unexpected stop {hits}")
        record()
    trace["stop"] = clock()
    if any(frames.values()):
        raise RuntimeError("incomplete calls")
    if plain:
        trace["maps"] = mappings()
    state("stopped")
    if cfg["omit"] == "residue":
        # No more events are consumed. All session probes are still live.
        for phase in ("F2", "F3"):
            if not state("deny-" + phase):
                raise RuntimeError("residue negative did not trigger")
    for addr, bp in active.items():
        number = bp.number
        bp.delete()
        trace["changes"].append(dict(action="delete", bp=number, addr=addr, ns=clock()))
    if state("cleared"):
        raise RuntimeError("probe still enabled")
    gdb.events.stop.disconnect(on_stop)
    end_bp.delete()
    command("continue")
    trace["exit"] = int(gdb.parse_and_eval("$_exitcode"))
    trace["event_count"] = len(trace["events"])
    state("after")
    for channel, listener in listeners:
        channel.disconnect(listener)
    trace["finish"] = clock()
    with (out / "trace.json").open("x") as f:
        json.dump(trace, f, separators=(",", ":"))


if "out" in globals():  # Standalone D1 / D2 request from capture.py.
    initialize(Path(out), json.loads((Path(out)/"request.json").read_text()))
    observe()

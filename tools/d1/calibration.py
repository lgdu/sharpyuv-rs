# SPDX-License-Identifier: BSD-3-Clause
"""Reconcile the direct client's independent call log, buffer dump and trace."""

import json
import struct
from collections import defaultdict, deque

F0 = ("one", "zero", "one", "hundred", "error", "cold", "policy", "concurrent")
MODES = ("direct", "options", "one", "zero", "hundred", "error", "cold", "policy", "concurrent")
INIT = "SharpYuvInit"
CONVERT = "SharpYuvConvert"
OPTIONS = "SharpYuvConvertWithOptions"
STEPS = ("native", "native", "sse2", "wide", "native", "disabled", "native")
WEBP = [16839, 33059, 6420, 1048576, -9719, -19081, 28800, 8388608,
        28800, -24116, -4684, 8388608]
BT601 = [16829, 33039, 6416, 1048576, -9714, -19071, 28784, 8388608,
         28784, -24103, -4681, 8388608]
FULL12 = [19595, 38470, 7471, 0, -11058, -21710, 32768, 134217728,
          32768, -27439, -5329, 134217728]


def check(ok, message):
    if not ok:
        raise ValueError(message)


def steps(arm):
    return tuple("neon" if arm and p == "sse2" else p for p in STEPS)


def policies(mode, arm=False):
    """Policy for each outer conversion, in request order."""
    if mode == "policy":
        return [step for step in steps(arm) for _ in range(3)]
    check(mode in MODES, "unknown direct client mode")
    return ["auto"] * {"zero": 0, "hundred": 100, "error": 3, "cold": 3,
                       "concurrent": 4}.get(mode, 1)


def expected(mode, i):
    """Independent requests: entry, layout, matrix, transfer, output size, status."""
    if ((mode in ("cold", "policy") and i % 3 == 2)
            or (mode == "concurrent" and i in (0, 3))):
        return OPTIONS, [6, 774, 12, 258, 130, 130, 12, 129, 81], FULL12, 9, 31558, 1
    if mode in ("direct", "options", "cold", "policy"):
        entry = OPTIONS if mode == "options" or i % 3 else CONVERT
        return entry, [4, 16, 8, 4, 2, 2, 8, 4, 2], WEBP, 13, 12, 1
    invalid = mode == "error" and i == 1
    entry = OPTIONS if i % 2 and mode != "concurrent" else CONVERT
    matrix = BT601 if i & 2 and mode != "concurrent" else WEBP
    return entry, [4, -35, 9 if invalid else 8, -11, -5, -9, 8, 7, 3], matrix, 13, 61, int(not invalid)


def caller(mode, stdout, arm):
    records = [json.loads(line) for line in stdout.splitlines()]
    check(records and records[0]["mode"] == mode and records[0]["version"] == 0x40002,
          "caller mode or SharpYUV version")
    main = records[0]["tid"]
    requests, returns, init, queries = {}, {}, [], []
    pointers = {"disabled": 0}
    pending = {}
    for row in records[1:]:
        tid = row["tid"]
        check((tid != main) == (mode == "concurrent"), "caller thread")
        if "init" in row:
            name = row["init"]
            check(mode == "policy" and len(init) < len(STEPS) and name == steps(arm)[len(init)]
                  and len(requests) == 3 * len(init) and not pending, "caller init order")
            check(row["pointer"] == pointers.setdefault(name, row["pointer"])
                  and len(set(pointers.values())) == len(pointers), "callback identity")
            init.append(row)
            queries.append(set())
        elif "query" in row:
            name, feature = row["query"], row["feature"]
            check(init and name == init[-1]["init"] and name != "disabled"
                  and not arm and feature in (0, 5), "callback query")
            if name != "native" or feature != 5:
                check(row["result"] == int(name != "wide" and feature == 0), "callback value")
            queries[-1].add(feature)
        elif "fn" in row:
            i = row["id"]
            check(i not in requests and tid not in pending, "duplicate caller request")
            if mode != "concurrent":
                check(i == len(requests), "caller request order")
            requests[i] = row
            pending[tid] = i
        else:
            i = row["id"]
            check(i not in returns and pending.pop(tid, None) == i, "caller return pairing")
            returns[i] = row
    check(not pending and set(requests) == set(returns) == set(range(len(policies(mode)))),
          "caller request set")
    if mode == "policy":
        check(len(init) == len(STEPS) and (arm or all(0 in queries[j] for j in (0, 2, 3, 4, 6))),
              "missing CPU callback query")
    if mode == "concurrent":
        a, b, c, d = [requests[i] for i in range(4)]
        check(a["tid"] != b["tid"] and a["tid"] == c["tid"] and b["tid"] == d["tid"]
              and a["args"][6] == c["args"][6] - 22 and b["args"][6] - 22 == d["args"][6],
              "worker or output buffer reuse")
    return records, requests, returns


def check_planes(mode, requests, returns, yuv, arm):
    samples, offset, reference = [], 0, {}
    for i, policy in enumerate(policies(mode, arm)):
        row = requests[i]
        entry, layout, matrix, transfer, size, status = expected(mode, i)
        args = row["args"]
        check(row["fn"] == entry and len(args) == 16
              and [args[j] for j in (3, 4, 5, 7, 9, 11, 12, 13, 14)] == layout,
              f"caller layout {i}")
        check(row["matrix"] == matrix and row["transfer"] == transfer
              and (entry == OPTIONS or row["matrix_ptr"] == args[15]), f"caller matrix {i}")
        check(returns[i]["result"] == status and returns[i]["bytes"] == size,
              f"caller result {i}")
        data = yuv[offset:offset + size]
        offset += size
        check(len(data) == size and (data != b"\xa5" * size) == bool(status),
              f"missing or stale planes {i}")
        if size == 61:
            for base, pitch, width, height in ((0, 11, 7, 3), (33, 5, 4, 2), (43, 9, 4, 2)):
                for line in range(height):
                    pos = base + pitch * line + width
                    check(data[pos:pos + pitch - width] == b"\xa5" * (pitch - width),
                          f"plane padding at byte {pos} request {i}")
        wide = arm or policy in ("disabled", "wide")
        if transfer == 9:
            sample = struct.unpack_from("<H", data, 2 * (78 * 129 + 91))[0]
            check(sample == (3341 if wide else 3367), f"Log100 Y(91,78) request {i}")
            samples.append(sample)
        key = (size, tuple(matrix), status, transfer == 9 and wide)
        check(reference.setdefault(key, data) == data, f"repeated conversion planes {i}")
    check(offset == len(yuv), "trailing plane bytes")
    return samples


def check_trace(records, returns, events):
    # A delegated WithOptions is nested in Convert. Only the outer call may
    # consume a caller request. Match each thread's queue independently.
    queue, stack = defaultdict(deque), defaultdict(list)
    for row in records:
        if "init" in row or "fn" in row:
            queue[row["tid"]].append(row)
    for event in events:
        fn = event["fn"]
        if fn not in (CONVERT, OPTIONS, INIT):
            continue
        tid = event["tid"]
        frames = stack[tid]
        if event["kind"] == "return":
            check(frames and frames[-1][0] == fn, "trace return pairing")
            _, row = frames.pop()
            if fn != INIT:
                check(event["result"] == returns[row["id"]]["result"], "trace return value")
            continue
        check(event["kind"] == "enter", "trace event kind")
        internal = event["caller"].startswith("libsharpyuv")
        check(internal == bool(frames), "trace caller nesting")
        if internal:
            parent, row = frames[-1]
            check((parent == CONVERT and fn == OPTIONS)
                  or (parent in (CONVERT, OPTIONS) and fn == INIT), "trace delegation")
        else:
            check(queue[tid], "trace unexpected request")
            row = queue[tid].popleft()
            check(fn == row.get("fn", INIT), "trace request order")
        args = event["args"]
        if fn == INIT:
            if internal:
                check(event["init"] == "preserve" and args[0], "internal initialization policy")
            else:
                kind = "callback" if row["pointer"] else "disable"
                check(args == [row["pointer"]] and event["init"] == kind, "explicit initialization")
        else:
            n = 15 if internal else 16
            check(len(args) == 16 and args[:n] == row["args"][:n], "trace parameters")
            check(event["matrix"] == row["matrix"], "trace matrix")
            if fn == OPTIONS:
                check(event["transfer"] == row["transfer"]
                      and event["matrix_ptr"] == row["matrix_ptr"], "trace options")
        frames.append((fn, row))
    check(not any(stack.values()) and not any(queue.values()), "trace incomplete")


def validate(mode, stdout, yuv, events=None, arm=False):
    """Return actual caller counts. Only observed runs pass an event sequence."""
    records, requests, returns = caller(mode, stdout, arm)
    samples = check_planes(mode, requests, returns, yuv, arm)
    if events is not None:
        check_trace(records, returns, events)
    return {
        "calls": len(requests),
        "successes": sum(row["result"] for row in returns.values()),
        "entries": {fn: sum(row["fn"] == fn for row in requests.values())
                    for fn in (CONVERT, OPTIONS)},
        "samples": samples,
    }


def negatives(mode, stdout, yuv, events, arm=False):
    """Exercise individual deep checks on copies without altering the source."""
    rejected = []
    validate(mode, stdout, yuv, events, arm)

    def reject(name, damaged, reason):
        try:
            validate(mode, stdout, yuv, damaged, arm)
        except ValueError as exc:
            check(str(exc) == reason, f"{name} rejected for unrelated reason {exc}")
            rejected.append(name)
        else:
            raise ValueError(f"accepted damaged {name}")

    if mode == "policy":
        disabled = False
        for i, event in enumerate(events):
            if event["fn"] == INIT and event["kind"] == "enter":
                if disabled and event["init"] == "preserve":
                    copy = list(events)
                    copy[i] = dict(event, init="callback")
                    reject("false-restore", copy, "internal initialization policy")
                    break
                disabled = event["init"] == "disable"
    if mode == "hundred":
        i = next(i for i, e in enumerate(events) if e["fn"] == CONVERT and e["kind"] == "enter")
        j = next(i for i, e in enumerate(events) if e["fn"] == CONVERT and e["kind"] == "return")
        reject("duplicate-entry", events[:i+1] + events[i:], "trace caller nesting")
        reject("deleted-return", events[:j] + events[j+1:], "trace caller nesting")
        reject("truncation", events[:j], "trace incomplete")
        for field, reason in (("matrix", "trace matrix"), ("args", "trace parameters")):
            copy = list(events)
            values = list(events[i][field])
            values[-1] += 1
            copy[i] = dict(events[i], **{field: values})
            reject("corrupt-" + field, copy, reason)
    if mode == "concurrent":
        outer = [i for i, e in enumerate(events) if e["fn"] in (CONVERT, OPTIONS)
                 and e["kind"] == "enter" and not e["caller"].startswith("libsharpyuv")]
        i, j = outer[:2]
        check(events[i]["tid"] != events[j]["tid"], "expected distinct workers")
        copy = list(events)
        copy[i], copy[j] = dict(events[i], tid=events[j]["tid"]), dict(events[j], tid=events[i]["tid"])
        reject("swapped-request", copy, "trace request order")
    return rejected

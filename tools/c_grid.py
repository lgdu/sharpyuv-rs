#!/usr/bin/env python3
"""Verify call-site records independently of the C client's loops and asserts."""
from collections import Counter
import csv
import hashlib
import itertools
from pathlib import Path
import shutil
import subprocess
import sys

# Freeze the ordered case keys and outer entry points before starting a client.
CASES = list(itertools.product((8, 10, 12, 16), (8, 10, 12), range(6),
                               (1, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18)))
ENTRIES = ["SharpYuvConvert" if tf == 13 else "SharpYuvConvertWithOptions"
           for _, _, _, tf in CASES]
EXPECTED = Counter(ENTRIES)
PRESETS = 5 * 48
PLANES = [(2 * 39 * 13, 0xba), (2 * 19 * 7, 0xab), (2 * 20 * 7, 0xac)]
BLOCK = 48 + sum(length for length, _ in PLANES)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def verify(rows, data):
    counts = {entry: Counter() for entry in EXPECTED}
    for i, row in enumerate(rows):
        index, phase = divmod(i, 3)
        require(index < len(CASES) and len(row) == 8, "extra or malformed record")
        request, ib, ob, layout, tf, entry, event, value = row
        require(int(request) == index + 1 and
                tuple(map(int, (ib, ob, layout, tf))) == CASES[index],
                f"wrong request key at {index + 1}")
        require(entry == ENTRIES[index], f"wrong entry at {request}")
        expected = ("call", "return", "output")[phase]
        require(event == expected, f"missing {expected} at {request}")
        count = counts[entry]
        if event == "return":
            count["returned"] += 1
            require(value == "1", f"conversion failed at {request}")
            count["successful"] += 1
        elif event == "call":
            require(value == "1", f"invalid call at {request}")
            count["started"] += 1
        else:
            pos = PRESETS + index * BLOCK + 48
            require(int(value) == BLOCK and len(data) >= pos + BLOCK - 48,
                    f"short output at {request}")
            for length, fill in PLANES:
                require(data[pos:pos + length] != bytes([fill]) * length,
                        f"untouched plane at {request}")
                pos += length
            count["outputs"] += 1
    require(len(rows) == 3 * len(CASES), "incomplete call log")
    require(len(data) == PRESETS + len(CASES) * BLOCK, "wrong stream size")
    return counts


def execute(exe, prefix, ndebug, fault=None):
    log = prefix.with_suffix(".csv")
    output = prefix.with_suffix(".bin")
    with output.open("xb") as stream:
        result = subprocess.run([exe, log] + ([fault] if fault else []),
                                stdout=stream, stderr=subprocess.PIPE)
    expected_status = 1 if fault == "--reject" else 0
    require(result.returncode == expected_status,
            f"{prefix} exited {result.returncode}, expected {expected_status}: "
            + result.stderr.decode(errors="replace"))
    with log.open(newline="") as file:
        records = csv.reader(file)
        require(next(records) == ["ndebug", str(ndebug)], "wrong assertion mode")
        return list(records), output.read_bytes()


def controls(directory, ndebug, rows, data):
    failures = []

    def expect_failure(fault, records, output, reason):
        try:
            verify(records, output)
        except ValueError as error:
            if str(error) != reason:
                raise
            failures.append((ndebug, fault, str(error)))
        else:
            raise ValueError(f"counter failed to detect: {reason}")

    exe = directory / f"shared-{ndebug}"
    skipped, filled = execute(exe, directory / f"skip-{ndebug}", ndebug, "--skip")
    require(len(filled) == len(data) and len(skipped) == len(CASES), "bad skip control")
    expect_failure("skipped calls", skipped, filled, "missing call at 1")
    # Drop request 2 and repeat the first triplet without changing the count.
    expect_failure("duplicate request", rows[:3] + rows[:3] + rows[6:], data,
                   "wrong request key at 2")
    rejected, _ = execute(exe, directory / f"reject-{ndebug}", ndebug, "--reject")
    require(len(rejected) == 2 and rejected[-1][-2:] == ["return", "0"], "bad failure control")
    # Pair a real failed return with the complete previous output.
    expect_failure("stale output", rejected + rows[2:], data, "conversion failed at 1")
    expect_failure("truncation", rows, data[:-1], f"short output at {len(CASES)}")
    return failures


def main(directory, rust):
    summary, historical, negatives = [], [], []
    reference = None
    for kind in ("upstream", "upstream-shared", "shared", "static"):
        if kind == "shared":
            shutil.copyfile(rust, directory / "lib/libsharpyuv.so.0.1.2")
        for ndebug in (0, 1):
            exe = "shared" if kind == "upstream-shared" else kind
            rows, data = execute(directory / f"{exe}-{ndebug}",
                                 directory / f"{kind}-{ndebug}", ndebug)
            counts = verify(rows, data)
            if reference is None:
                reference = data
            require(data == reference, f"output mismatch: {kind} NDEBUG={ndebug}")
            if kind == "shared":
                negatives.extend(controls(directory, ndebug, rows, data))
            digest = hashlib.sha256(data).hexdigest()
            for entry, count in counts.items():
                summary.append((kind, ndebug, entry, EXPECTED[entry], count["started"],
                                count["returned"], count["successful"], count["outputs"], digest))
            # Keep the original three-row format for tools/report.py.
            if not ndebug and kind != "upstream-shared":
                successes = sum(c["successful"] for c in counts.values())
                historical.append((kind, successes, len(data), digest))
    for name, header, records in [
        ("c-api", "client,conversions,bytes,sha256", historical),
        ("c-api-grid", "client,ndebug,entry,expected,started,returned,successful,outputs,sha256",
         summary),
        ("c-api-controls", "ndebug,fault,rejection", negatives),
    ]:
        with (directory / f"{name}.csv").open("x", newline="") as file:
            writer = csv.writer(file, lineterminator="\n")
            writer.writerow(header.split(","))
            writer.writerows(records)


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))

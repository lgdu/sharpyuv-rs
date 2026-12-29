#!/usr/bin/env python3
"""Observe worker threads outside the timed run using Linux /proc."""
import argparse
import csv
import os
from pathlib import Path
import subprocess
import sys

import bench


def observe(worker, mode, args, cpu):
    seen = []
    cmd = [worker, mode, *map(str, args)]
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, text=True) as proc:
        status = Path(f"/proc/{proc.pid}/status")
        while proc.poll() is None:
            try:
                lines = status.read_text().splitlines()
            except (ProcessLookupError, FileNotFoundError):
                break
            values = dict(line.split(":", 1) for line in lines if ":" in line)
            if values.get("State", "").strip().startswith("Z"):
                break
            if values["Cpus_allowed_list"].strip() != str(cpu):
                raise RuntimeError("worker CPU affinity changed")
            seen.append(int(values["Threads"]))
            try:
                proc.wait(timeout=0.002)
            except subprocess.TimeoutExpired:
                continue
        line = proc.stdout.read().strip()
        if proc.wait():
            raise RuntimeError(f"failed to run {worker} {mode}")
    if len(seen) <= 5 or set(seen) != {1}:
        raise RuntimeError(f"expected a single thread for {worker} {mode}, observed {seen}")
    return len(seen), max(seen), line.split(",")[-1]


def run(previous):
    cpu = min(os.sched_getaffinity(0))
    os.sched_setaffinity(0, {cpu})
    name, *args = next(item for item in bench.SAMPLES if item[0] == "noise12MP")
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(("name", "version", "mode", "cpu", "observations", "max_threads", "fnv64"))
    cases = [("after", bench.WORKER, mode) for mode in bench.MODES]
    cases.append(("before", previous.resolve(), "auto"))
    digests = set()
    for version, worker, mode in cases:
        count, threads, digest = observe(worker, mode, args, cpu)
        digests.add(digest)
        writer.writerow((name, version, mode, cpu, count, threads, digest))
    if len(digests) != 1:
        raise RuntimeError("inconsistent output during thread sampling")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("previous", type=Path, help="earlier Rust worker used for paired timings")
    run(parser.parse_args().previous)

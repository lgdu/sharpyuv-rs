#!/usr/bin/env python3
"""Compare two already built SharpYUV workers on the same Linux CPU."""
import argparse
import csv
import hashlib
import os
from pathlib import Path
import platform
import statistics
import subprocess

import bench


def run(baseline, candidate, folder, repeats, names):
    workers = {"before": baseline.resolve(), "after": candidate.resolve()}
    if workers["before"].samefile(workers["after"]):
        raise ValueError("save the previous executable before rebuilding")
    cpu = min(os.sched_getaffinity(0))
    os.sched_setaffinity(0, {cpu})
    folder.mkdir(parents=True, exist_ok=True)
    ref = Path(os.environ.get("REF_DIR", bench.ROOT / "target/reference"))
    with (folder / "paired-host.csv").open("w", newline="") as f:
        host = csv.writer(f, lineterminator="\n")
        host.writerow(["version", "arch", "cpu", "backend", "worker_sha256"])
        backends = set()
        for version, exe in workers.items():
            backend = subprocess.check_output([exe, "backend"], text=True).strip()
            backends.add(backend)
            host.writerow([version, platform.machine(), cpu, backend,
                           hashlib.sha256(exe.read_bytes()).hexdigest()])
        if len(backends) != 1:
            raise ValueError("backend mismatch")
    with (folder / "paired-trials.csv").open("w", newline="") as f, \
            (folder / "paired-summary.csv").open("w", newline="") as g:
        raw = csv.writer(f, lineterminator="\n")
        raw.writerow(["name", "trial", "version", "ns", "peak_kib", "iterations", "passes", "fnv64"])
        summary = csv.writer(g, lineterminator="\n")
        summary.writerow(["name", "before_ms", "after_ms", "time_saved_pct",
                          "before_kib", "after_kib", "iterations", "passes", "fnv64"])
        for name, *args in bench.SAMPLES:
            if names and name not in names:
                continue
            env = dict(os.environ, SHARP_PPM=str(ref / f"{name}.ppm"))

            def call(label, mode):
                cmd = [workers[label], mode, *map(str, args)]
                return subprocess.check_output(cmd, env=env, text=True).strip().split(",")

            # Compare each worker to its linked C reference pixel by pixel
            # outside the timed trials. Require identical global convergence.
            selection = call("before", "check")
            if selection != call("after", "check"):
                raise ValueError(f"convergence mismatch for {name}")
            times = {label: [] for label in workers}
            peaks = {label: [] for label in workers}
            digest = None
            for trial in range(-2, repeats):
                order = ("before", "after") if trial % 2 == 0 else ("after", "before")
                for label in order:
                    row = call(label, "auto")
                    if digest is None:
                        digest = row[4]
                    if row[2:4] != selection or row[4] != digest:
                        raise ValueError(f"changed pixels or convergence for {name} on trial {trial}")
                    raw.writerow([name, trial, label, *row])
                    if trial >= 0:
                        times[label].append(int(row[0]))
                        peaks[label].append(int(row[1]))
            a, b = (statistics.median(times[label]) for label in workers)
            saved = 100 * (1 - b / a)
            summary.writerow([name, f"{a / 1e6:.6f}", f"{b / 1e6:.6f}", f"{saved:.4f}",
                              max(peaks["before"]), max(peaks["after"]), *selection, digest])
            print(f"{name}: {a / 1e6:.3f} -> {b / 1e6:.3f} ms, {saved:+.1f}% saved", flush=True)
            f.flush()
            g.flush()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path, help="saved target/oracle from the earlier revision")
    parser.add_argument("--candidate", type=Path, default=bench.WORKER)
    parser.add_argument("--output", type=Path, default=bench.ROOT / "target/report")
    parser.add_argument("--repeats", type=int, default=12)
    parser.add_argument("--only", nargs="+", choices=[row[0] for row in bench.SAMPLES])
    opt = parser.parse_args()
    if opt.repeats < 2 or opt.repeats % 2:
        parser.error("use a positive even number of repeats for balanced order")
    run(opt.baseline, opt.candidate, opt.output, opt.repeats, opt.only)

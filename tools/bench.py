#!/usr/bin/env python3
"""Linux, one process per measurement, three implementations, balanced order."""
import argparse
import csv
import hashlib
import itertools
import os
from pathlib import Path
import platform
import statistics
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
WORKER = ROOT / "target/oracle"
STANDARD = [
    # name, width, height, RGB depth, YUV depth, pattern, transfer
    ("gallery1", 550, 368, 8, 8, 6, "srgb"),
    ("gallery5", 1024, 752, 8, 8, 6, "srgb"),
    ("noise", 1920, 1080, 8, 8, 0, "srgb"),
    ("lines", 1921, 1081, 8, 8, 2, "srgb"),
    ("gradient", 3840, 2160, 8, 8, 1, "srgb"),
    ("noise10", 1920, 1080, 10, 10, 0, "srgb"),
    ("lines12", 2049, 1537, 12, 12, 2, "srgb"),
    ("rgb16", 1025, 769, 16, 8, 1, "srgb"),
    ("noise12MP", 4000, 3000, 8, 8, 0, "srgb"),
    ("gradient48MP", 8000, 6000, 8, 8, 1, "srgb"),
    ("pq", 640, 360, 10, 10, 1, "pq"),
    ("hlg", 640, 360, 12, 10, 0, "hlg"),
]
SMALL = [
    ("icon32", 32, 32, 8, 8, 2, "srgb"),
    ("thumb96", 96, 96, 8, 8, 2, "srgb"),
    ("thumb160", 160, 160, 8, 8, 0, "srgb"),
    ("thumb12bit", 129, 81, 12, 12, 3, "srgb"),
]
with (ROOT / "tools/kodak.csv").open() as f:
    KODAK = [(r["name"], int(r["width"]), int(r["height"]), 8, 8, 6, "srgb")
             for r in csv.DictReader(f)]
SAMPLES = STANDARD + SMALL + KODAK
MODES = ("original", "scalar", "auto")
ORDERS = list(itertools.permutations(MODES))
FIELDS = ("arch,name,width,height,input,output,pattern,transfer,trial,mode,"
          "ns,peak_kib,iterations,passes,fnv64").split(",")
SUMMARY = ("arch,name,width,height,input,output,transfer,repeats,original_ms,scalar_ms,auto_ms,"
           "original_kib,scalar_kib,auto_kib,speedup,simd_speedup,saved_percent,"
           "iterations,passes,fnv64").split(",")


def summarise(block):
    """Require a stable output, convergence and complete, balanced trial set."""
    first = block[0]
    runs = len(block) // len(MODES) - 2
    if runs < 1 or len(block) != (runs + 2) * len(MODES):
        raise ValueError("incomplete trials")
    if len({r["fnv64"] for r in block}) != 1:
        raise ValueError("pixel digest mismatch")
    info = {(r["iterations"], r["passes"]) for r in block if r["mode"] != "original"}
    if len(info) != 1:
        raise ValueError("different selection")
    iters, passes = info.pop()
    expected = [(str(i), m) for i in range(-2, runs) for m in ORDERS[i % 6]]
    if [(r["trial"], r["mode"]) for r in block] != expected:
        raise ValueError("missing or reordered observations")
    times, peaks = {}, {}
    for mode in MODES:
        group = [r for r in block if r["mode"] == mode and int(r["trial"]) >= 0]
        times[mode] = statistics.median(int(row["ns"]) for row in group)
        peaks[mode] = max(int(row["peak_kib"]) for row in group)
    return [
        *[first[k] for k in SUMMARY[:7]], runs,
        *[f"{times[m] / 1e6:.6f}" for m in MODES], *[peaks[m] for m in MODES],
        f"{times['original'] / times['auto']:.5f}", f"{times['scalar'] / times['auto']:.5f}",
        f"{100 * (1 - peaks['auto'] / peaks['original']):.4f}",
        iters, passes, first["fnv64"],
    ]


def run(folder, repeats, chosen):
    folder.mkdir(parents=True, exist_ok=True)
    arch = platform.machine()
    cpu = min(os.sched_getaffinity(0))
    os.sched_setaffinity(0, {cpu})
    backend = subprocess.check_output([WORKER, "backend"], text=True).strip()
    if backend != {"x86_64": "Avx2", "aarch64": "Neon"}[arch]:
        raise RuntimeError("required SIMD path unavailable")
    ref = Path(os.environ.get("REF_DIR", ROOT / "target/reference"))
    with (folder / "host.csv").open("w", newline="") as f:
        meta = csv.writer(f, lineterminator="\n")
        meta.writerow(["arch", "backend", "cpu", "kernel", "rust", "cc", "commit", "worker_sha256",
                       "processor", "source_tree"])
        processor = dict(line.strip().split(":", 1) for line in
                         Path("/proc/cpuinfo").read_text().split("\n\n")[0].splitlines() if ":" in line)
        processor = {k.strip(): v.strip() for k, v in processor.items()}
        name = processor.get("model name") or " ".join(
            processor.get(k, "?") for k in ("CPU implementer", "CPU part", "CPU revision"))

        def line(*args):
            return subprocess.check_output(args, text=True).splitlines()[0]
        revision, tree = "archive", ""
        if (ROOT / ".git").exists():
            revision = line("git", "-C", ROOT, "rev-parse", "HEAD")
            tree = line("git", "-C", ROOT, "rev-parse", "HEAD^{tree}")
        meta.writerow([arch, backend, cpu, platform.release(), line("rustc", "-V"),
                       line(os.environ.get("CC", "cc"), "--version"), revision,
                       hashlib.sha256(WORKER.read_bytes()).hexdigest(), name, tree])
    with (folder / "trials.csv").open("w", newline="") as f, (folder / "summary.csv").open("w", newline="") as s:
        raw = csv.DictWriter(f, fieldnames=FIELDS, lineterminator="\n")
        raw.writeheader()
        totals = csv.writer(s, lineterminator="\n")
        totals.writerow(SUMMARY)
        for name, *args in SAMPLES:
            if chosen and name not in chosen:
                continue
            def call(mode):
                env = dict(os.environ, SHARP_PPM=str(ref / f"{name}.ppm"))
                return subprocess.check_output([WORKER, mode, *map(str, args)], env=env, text=True).strip().split(",")
            # Compare all components directly in a separate untimed process.
            selection = call("check")
            rows = []
            for i in range(-2, repeats):
                for mode in ORDERS[i % 6]:
                    data = call(mode)
                    if mode != "original" and data[2:4] != selection:
                        raise RuntimeError("convergence changed")
                    values = [arch, name, *args, i, mode, *data]
                    row = dict(zip(FIELDS, map(str, values), strict=True))
                    raw.writerow(row)
                    rows.append(row)
            summary = summarise(rows)
            totals.writerow(summary)
            print(*summary, flush=True)
            f.flush()
            s.flush()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--output", type=Path, default=ROOT / "target/report")
    cli.add_argument("--repeats", type=int, default=12)
    cli.add_argument("--only", nargs="+", choices=[r[0] for r in SAMPLES])
    opt = cli.parse_args()
    if opt.repeats < 1:
        sys.exit("use a positive number of repetitions")
    run(opt.output, opt.repeats, opt.only)

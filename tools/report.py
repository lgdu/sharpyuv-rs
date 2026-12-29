#!/usr/bin/env python3
"""Audit the checked-in trials and produce the side-by-side Markdown report."""
import argparse
import csv
import itertools
from pathlib import Path
import re
from statistics import geometric_mean, median

import bench

ROOT = Path(__file__).resolve().parent.parent
DEFAULT = ROOT / "docs/results"
TARGETS = {"x86_64": "Avx2", "aarch64": "Neon"}
TRANSFERS = {"Bt709", "Bt470M", "Bt470Bg", "Bt601", "Smpte240", "Linear", "Log100",
             "Log100Sqrt10", "Iec61966", "Bt1361", "Srgb", "Bt2020_10", "Bt2020_12",
             "Pq", "Smpte428", "Hlg"}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read(folder, name):
    with (folder / f"{name}.csv").open(newline="") as file:
        data = list(csv.DictReader(file))
    require(data and all(None not in row and None not in row.values() for row in data),
            f"{name} is empty or truncated")
    return data


def total(rows, *columns):
    return sum(int(row[k]) for row in rows for k in columns)


def verify(folder, arch):
    backend = TARGETS[arch]
    curves = read(folder, "curves")
    require(len(curves) == 48 and
            {(r["bits"], r["transfer"]) for r in curves} ==
            set(itertools.product(["10", "12", "14"], TRANSFERS)), "curve coverage")
    require(all(r["linear_mismatches"] == r["gamma_mismatches"] == "0" for r in curves)
            and total(curves, "linear_samples", "gamma_samples") == 3332420, "curve errors")
    for ordinary, mixed in [("verify", "stress"), ("wide", "wide-stress")]:
        base, stress = read(folder, ordinary), read(folder, mixed)
        require(len(base) == 192 and
                {(r["input"], r["output"], r["transfer"]) for r in base} ==
                set(itertools.product(["8", "10", "12", "16"], ["8", "10", "12"], TRANSFERS)),
                "depth or transfer coverage")
        require(len(stress) == 16 and {r["transfer"] for r in stress} == TRANSFERS,
                "stress coverage")
        require(all(r["cases"] == "24" and total([r], "round2", "round3", "round4") == 24
                    for r in base), "iteration counts")
        require(all(r["cases"] == "64" for r in stress) and
                total(stress, "three_sweeps") > 0, "missing stress cases")
        require(all(r["backend"] == backend and r["u_samples"] == r["v_samples"]
                    and 0 <= int(r["replays"]) <= int(r["cases"]) for r in base + stress),
                "wrong backend, plane or replay count")
        require(total(base + stress, "y_samples", "u_samples", "v_samples") == 17898846,
                "missing pixels")
    clients = read(folder, "c-api")
    require([r["client"] for r in clients] == ["upstream", "shared", "static"] and
            all(r["conversions"] == "1152" and r["bytes"] == "1852656" and
                re.fullmatch("[0-9a-f]{64}", r["sha256"]) for r in clients) and
            len({r["sha256"] for r in clients}) == 1, "C client mismatch")
    if (folder / "heif.csv").exists():
        downstream = read(folder, "heif")
        require([r["pattern"] for r in downstream] == ["constant", "gradient", "line"]
                and all(r["records"] == "38332" for r in downstream), "downstream coverage")


def validate(folder, arch):
    verify(folder, arch)
    host, = read(folder, "host")
    require(host["arch"] == arch and host["backend"] == TARGETS[arch] and
            re.fullmatch("[0-9a-f]{64}", host["worker_sha256"]), "wrong host")
    raw = read(folder, "trials")
    summaries = read(folder, "summary")
    require(len(bench.SAMPLES) == len(summaries) == 40 and len(raw) == 1680, "trial count")
    require(list(raw[0]) == bench.FIELDS and list(summaries[0]) == bench.SUMMARY, "schema mismatch")
    results = {}
    for i, (sample, summary) in enumerate(zip(bench.SAMPLES, summaries, strict=True)):
        name = sample[0]
        block = raw[42 * i:42 * (i + 1)]
        require(all(tuple(r[k] for k in bench.FIELDS[:8]) == (arch, *map(str, sample)) and
                    int(r["ns"]) > 0 and int(r["peak_kib"]) > 0 and
                    re.fullmatch("[0-9a-f]{16}", r["fnv64"]) for r in block), f"trial {name}")
        expected = list(map(str, bench.summarise(block)))
        require(expected == list(summary.values()), f"{name} disagrees with raw trials")
        require(2 <= int(summary["iterations"]) <= 4 and 1 <= int(summary["passes"]) <= 3,
                f"invalid convergence {name}")
        results[name] = summary
    return host, results


def group(rows):
    def relative(n, d):
        return geometric_mean(float(r[n]) / float(r[d]) for r in rows)
    speed = relative("original_ms", "auto_ms")
    simd = relative("scalar_ms", "auto_ms")
    saving = 100 * (1 - relative("auto_kib", "original_kib"))
    return speed, 100 * (1 - 1 / speed), simd, saving


def paired(folder, host, results, repeats=12):
    """Audit the separate alternating-order Rust comparison, when supplied."""
    if not any(folder.glob("paired-*.csv")):
        return {}
    workers = read(folder, "paired-host")
    require([r["version"] for r in workers] == ["before", "after"] and
            all(r["arch"] == host["arch"] and r["cpu"] == host["cpu"] and
                r["backend"] == host["backend"] and
                re.fullmatch("[0-9a-f]{64}", r["worker_sha256"]) for r in workers),
            "paired workers or CPU mismatch")
    require(workers[0]["worker_sha256"] != workers[1]["worker_sha256"] == host["worker_sha256"],
            "unexpected paired worker")
    trials = read(folder, "paired-trials")
    summaries = read(folder, "paired-summary")
    block_size = 2 * (repeats + 2)
    require(len(trials) == len(results) * block_size and len(summaries) == len(results),
            "incomplete paired comparison")
    order = [(str(i), m) for i in range(-2, repeats) for m in
             (("before", "after") if i % 2 == 0 else ("after", "before"))]
    out = {}
    for i, (name, summary) in enumerate(zip(results, summaries, strict=True)):
        rows = trials[i * block_size:(i + 1) * block_size]
        require([(t["trial"], t["version"]) for t in rows] == order, f"paired order for {name}")
        keys = ("name", "fnv64", "iterations", "passes")
        require(all(t[k] == summary[k] == results[name][k] for t in rows for k in keys)
                and all(int(t["ns"]) > 0 and int(t["peak_kib"]) > 0 for t in rows),
                f"paired output or measurement for {name}")
        times = []
        for version in ("before", "after"):
            valid = [t for t in rows if t["version"] == version and int(t["trial"]) >= 0]
            ns = median(int(t["ns"]) for t in valid)
            peak = max(int(t["peak_kib"]) for t in valid)
            require(summary[version + "_ms"] == f"{ns / 1e6:.6f}" and
                    int(summary[version + "_kib"]) == peak, f"paired summary for {name}")
            times.append(ns)
        require(summary["time_saved_pct"] == f"{100 * (1 - times[1] / times[0]):.4f}",
                f"paired time saving for {name}")
        out[name] = summary
    return out


def icon_recheck(folder, host, results):
    extra = folder / "icon32-recheck"
    if not extra.exists():
        return None
    require(read(extra, "paired-host") == read(folder, "paired-host"), "recheck worker mismatch")
    return paired(extra, host, {"icon32": results["icon32"]}, 240)["icon32"]


def render(root):
    runs = {arch: validate(root / arch, arch) for arch in TARGETS}
    revision = runs["x86_64"][0]["commit"]
    same_revision = len({h["commit"] for h, _ in runs.values()}) == 1
    trees = {h.get("source_tree", "") for h, _ in runs.values()}
    require(len(trees) == 1, "different source trees")
    source = f"Both Linux runs used revision `{revision}`. "
    if not same_revision:
        tree, = trees
        require(re.fullmatch("[0-9a-f]{40}", tree), "missing shared source tree")
        source = (f"Both runs used the complete source tree of revision `{revision}`. "
                  f"The ARM64 runner used a separate snapshot with the identical Git tree `{tree}`. "
                  "Each host file records its checkout and the SHA-256 of its worker. ")
    pages = [
        "# Native SharpYUV measurements", "",
        source +
        "The baseline is SharpYUV 0.4.2 from libwebp 1.6.0 with SIMD enabled. "
        "Each trial performs one complete RGB to YUV 4:2:0 conversion on one logical CPU.", "",
        "For each input and implementation we discard two warm-ups, take the median of 12 "
        "elapsed times and the largest of 12 process peak RSS readings. "
        "RSS includes the resident input and output. A positive saving means lower memory use. "
        "See the [method and reproduction steps](../validation.md).", "",
        "## Equal-weight comparison", "",
        "Each group uses the geometric mean of the per-image ratios. "
        "The SIMD column isolates the gain over the same Rust code with scalar kernels. "
        "The first three groups partition the 38 sRGB cases. The HDR group is separate.", "",
        "| CPU | Group | Inputs | C / Rust | Time saved | Scalar / SIMD | RSS saved |",
        "|---|---|---:|---:|---:|---:|---:|",
    ]
    photos = bench.STANDARD[:2] + bench.KODAK
    groups = [("Photos", photos), ("Large synthetic", bench.STANDARD[2:10]),
              ("Thumbnails", bench.SMALL), ("All sRGB", photos + bench.STANDARD[2:10] + bench.SMALL),
              ("PQ and HLG", bench.STANDARD[10:])]
    for arch, (_, results) in runs.items():
        for label, subset in groups:
            rows = [results[s[0]] for s in subset]
            speed, saved, simd, mem = group(rows)
            pages.append(f"| {arch} | {label} | {len(rows)} | {speed:.2f}× | {saved:.1f}% "
                         f"| {simd:.2f}× | {mem:.1f}% |")
    pages += ["", "The two HDR cases amplify the effect of caching the original transfer "
              "equations. They do not predict the speedup of an HEIC, AVIF or WebP codec.", ""]
    comparisons = {arch: paired(root / arch, *run) for arch, run in runs.items()}
    if any(comparisons.values()):
        require(all(comparisons.values()), "missing paired data on one architecture")
        pages += ["## Change from the previous Rust implementation", "",
                  "This separate run alternates the two Rust workers on one logical CPU. "
                  "Each input has 12 timed calls per revision after two discarded rounds. "
                  "Both workers use automatic SIMD dispatch and must match their linked C "
                  "reference, the output digest, the iteration count and the number of sweeps. "
                  "The group values use the geometric mean of the per-image ratios. "
                  "See the [revision and build instructions](../validation.md#compare-two-rust-revisions).", "",
                  "| CPU | Group | Faster | Before / after | Time saved | Peak RSS saved |",
                  "|---|---|---:|---:|---:|---:|"]
        for arch, rows in comparisons.items():
            for group_name, subset in [*groups, ("All inputs", bench.SAMPLES)]:
                items = [rows[s[0]] for s in subset]
                time = geometric_mean(float(r["after_ms"]) / float(r["before_ms"]) for r in items)
                memory = geometric_mean(int(r["after_kib"]) / int(r["before_kib"]) for r in items)
                wins = sum(float(r["time_saved_pct"]) > 0 for r in items)
                pages.append(f"| {arch} | {group_name} | {wins}/{len(items)} | {1/time:.2f}× "
                             f"| {100*(1-time):.1f}% | {100*(1-memory):.1f}% |")
        pages += [""]
        for arch, rows in comparisons.items():
            slower = [f"`{name}` ({-float(r['time_saved_pct']):.1f}% longer)" for name, r in rows.items()
                      if float(r["time_saved_pct"]) < 0]
            note = ("The 12-round median increased for " + ", ".join(slower)
                    if slower else "No input was slower")
            pages += [f"**{arch}** · [Workers]({arch}/paired-host.csv) · "
                      f"[Per-input comparison]({arch}/paired-summary.csv) · "
                      f"[Raw trials]({arch}/paired-trials.csv). {note}.", ""]
            extra = icon_recheck(root / arch, *runs[arch])
            if extra:
                path = f"{arch}/icon32-recheck"
                pages += [f"A separate 240-round check of `icon32` used the same workers. "
                          f"Median time changed from {float(extra['before_ms'])*1000:.1f} µs to "
                          f"{float(extra['after_ms'])*1000:.1f} µs. "
                          "The group counts and ratios above use the original 12 rounds. "
                          f"[Summary]({path}/paired-summary.csv) · [Trials]({path}/paired-trials.csv).", ""]
    for arch, (host, results) in runs.items():
        backend = host["backend"].upper()
        c = "SSE2" if arch == "x86_64" else "NEON"
        pages += [f"## {arch} · C {c} and Rust {backend}", "",
                  f"{host['processor']} · {host['rust']} · {host['cc']}. "
                  f"[Environment]({arch}/host.csv) · [Raw trials]({arch}/trials.csv) · "
                  f"[Per-case summaries]({arch}/summary.csv)", "",
                  "| Input | Size | Bits | C ms | Scalar ms | SIMD ms | C / SIMD | C MiB | SIMD MiB | Saved | Sweeps |",
                  "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
        for name, r in results.items():
            times = " | ".join(f"{float(r[k + '_ms']):.3f}" for k in bench.MODES)
            rss = " | ".join(f"{int(r[k + '_kib']) / 1024:.2f}" for k in ["original", "auto"])
            pages.append(f"| {name} | {r['width']}×{r['height']} | {r['input']}→{r['output']} "
                         f"| {times} | {float(r['speedup']):.2f}× | {rss} | "
                         f"{float(r['saved_percent']):.1f}% | {r['passes']} |")
        pages += [""]
    pages += ["## Variation across inputs", "",
              "The two thresholds here are reference points for interpreting a result. "
              "They are evaluated for each image separately before rounding the displayed percentages.", "",
              "| CPU | Faster and lower RSS | At least 2× and 30% lower RSS | Below either threshold |",
              "|---|---:|---:|---|"]
    for arch, (_, rows) in runs.items():
        wins = sum(float(r["original_ms"]) > float(r["auto_ms"]) and
                   int(r["original_kib"]) > int(r["auto_kib"]) for r in rows.values())
        missed = [name for name, r in rows.items()
                  if float(r["original_ms"]) < 2 * float(r["auto_ms"]) or
                  10 * int(r["auto_kib"]) > 7 * int(r["original_kib"])]
        pages.append(f"| {arch} | {wins}/{len(rows)} | {len(rows) - len(missed)}/{len(rows)} | "
                     + (", ".join(missed) or "None") + " |")
    pages += [""]
    for arch, (_, rows) in runs.items():
        slower = [name for name, r in rows.items() if float(r["scalar_ms"]) < float(r["auto_ms"])]
        if slower:
            pages += [f"On {arch}, the Rust scalar path was quicker than automatic SIMD on "
                      + ", ".join(slower) + ". Small cold calls are sensitive to dispatch and timing overhead.", ""]
    left, right = [r for _, r in runs.values()]
    different = [name for name in left if left[name]["fnv64"] != right[name]["fnv64"]]
    pages += ["## Pixel checks", "",
              "Each platform passed 4,608 grid cases and 1,024 stress cases with both native "
              "and scalar C builds. Both Rust kernels matched every Y, U and V sample of each "
              "matching reference. Every benchmark image also passed a direct comparison before timing.", "",
              "Cross-platform digest differences in the 40 benchmarks occurred for "
              + (", ".join(f"`{name}`" for name in different) if different else "no inputs")
              + ". These are also differences between the two C builds. The per-platform "
                "acceptance criterion is exact equality with the corresponding C reference.", ""]
    return "\n".join(pages)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--root", type=Path, default=DEFAULT)
    cli.add_argument("--check", action="store_true")
    opts = cli.parse_args()
    report = render(opts.root)
    if opts.check:
        require(report == (opts.root / "README.md").read_text(), "stale results report")
        print("Verified both differential suites, all recorded trials and the generated report")
    else:
        print(report, end="")

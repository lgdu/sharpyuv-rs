#!/usr/bin/env python3
"""Build a standalone, offline Chinese data explorer from the verified CSV files."""
import json
from pathlib import Path

from report import DEFAULT, TARGETS, bench, icon_recheck, paired, render, validate, read


def build(root):
    # Check identical revisions and every original summary before making charts.
    render(root)
    platforms = {}
    for arch in TARGETS:
        host, rows = validate(root / arch, arch)
        recordings = read(root / arch, "trials")
        revisions = paired(root / arch, host, rows)
        pairs = read(root / arch, "paired-trials") if revisions else []
        extra = icon_recheck(root / arch, host, rows)
        for name, row in rows.items():
            row["trials"] = {
                m: [round(int(t["ns"]) / 1e6, 6) for t in recordings
                    if t["mode"] == m and t["name"] == name and int(t["trial"]) >= 0]
                for m in bench.MODES
            }
            if revisions:
                r = revisions[name]
                row["paired"] = {
                    "original_ms": r["before_ms"], "auto_ms": r["after_ms"],
                    "original_kib": r["before_kib"], "auto_kib": r["after_kib"],
                    "speedup": float(r["before_ms"]) / float(r["after_ms"]),
                    "saved_percent": 100 * (1 - int(r["after_kib"]) / int(r["before_kib"])),
                    "trials": {
                        key: [round(int(t["ns"]) / 1e6, 6) for t in pairs
                              if t["name"] == name and t["version"] == version and int(t["trial"]) >= 0]
                        for key, version in [("original", "before"), ("auto", "after")]
                    }
                }
                if name == "icon32" and extra:
                    row["paired"]["recheck"] = [float(extra[k + "_ms"]) * 1000
                                                for k in ("before", "after")]
        platforms[arch] = {"host": host, "results": rows}
    labels = {"gallery1": "WebP 图库 1", "gallery5": "WebP 图库 5",
              "noise": "1080p 噪声", "lines": "奇数宽高细线", "gradient": "4K 渐变",
              "noise10": "10 位噪声", "lines12": "12 位细线", "rgb16": "16 位渐变",
              "noise12MP": "1200 万像素噪声", "gradient48MP": "4800 万像素渐变",
              "pq": "PQ 渐变", "hlg": "HLG 噪声", "icon32": "32 像素细线",
              "thumb96": "96 像素细线", "thumb160": "160 像素噪声",
              "thumb12bit": "12 位饱和色"}
    for name, *_ in bench.KODAK:
        labels[name] = "Kodak " + name[-2:]
    groups = {"photos": bench.STANDARD[:2] + bench.KODAK, "large": bench.STANDARD[2:10],
              "small": bench.SMALL, "hdr": bench.STANDARD[10:]}
    lists = {k: [r[0] for r in rs] for k, rs in groups.items()}
    lists["srgb"] = lists["photos"] + lists["large"] + lists["small"]
    lists["all"] = lists["srgb"] + lists["hdr"]
    data = json.dumps([platforms, labels, lists], ensure_ascii=False).replace("<", "\\u003c")
    return Path(__file__).with_name("compare.html").read_text().replace("/*BENCH_DATA*/", data)


if __name__ == "__main__":
    print(build(DEFAULT))

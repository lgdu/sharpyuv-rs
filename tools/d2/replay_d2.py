#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Reconstruct D2 results solely from the pinned M1 parents and sealed guest files."""
import argparse
from pathlib import Path
import sys
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import HERE, MODELS, RULES, d1, digest, read, require, review, tree
from check_run import compute_vm
from upstream import write


def evidence(root):
    return {k: tree(root/k) for k in ("parents", "raw", "tools")}


def check_scripts(approved, actual):
    for name, item in approved.items():
        require(actual.get(name) == item, "verifier mismatch " + name)


def compute(root):
    manifest = digest(root/"manifest.json")
    seal = read(root/"seal.json")
    require(seal["rules"] == RULES and seal["manifest"] == manifest, "manifest identity")
    require(evidence(root) == read(root/"manifest.json"), "changed, missing or extra raw data")
    require(seal["tools"] == read(root/"manifest.json")["tools"] and seal["plans"] ==
            {m:digest(root/"raw"/m/"plan.json") for m in MODELS}, "frozen tool or plan identity")
    check_scripts(seal["tools"], tree(HERE.parent))
    review.reject("verifier mismatch /d1/compare.py", check_scripts,
                  {"/d1/compare.py": {"sha256": digest(HERE.parent/"d1/compare.py")}},
                  {"/d1/compare.py": {"sha256": "old"}})
    require(set(MODELS) == {d.name for d in (root/"raw").iterdir()}, "missing deployment")
    vms = {model: compute_vm(root/"raw"/model, root/"parents"/arch, model)
           for model, arch in MODELS.items()}
    require(len({v["runtime"]["boot"] for v in vms.values()}) == len(vms), "reused VM")
    x1, x2 = vms["IvyBridge"], vms["Haswell-noTSX"]
    require(x1["selection"] == x2["selection"] and x1["codec"] == x2["codec"] and
            x1["prefix"] == x2["prefix"] and x1["environment"] == x2["environment"], "x86 deployment drift")
    # This supplements the same-machine A/B comparisons. Do not pool high-depth
    # initialization cases from different arithmetic configurations.
    main = [r for vm in vms.values() for r in vm["primary"]]
    require(len({(r["output"],r["rgba"]) for r in main}) == 1, "primary cross check")
    return dict(rules=RULES, manifest=manifest, batch=seal["batch"], deployment="D2 pass",
                scope="M1 cwebp and direct C deployment only. Full M2 matrix pending.",
                primary=dict(count=len(main), size=main[0]["size"], webp=main[0]["output"], rgba=main[0]["rgba"]),
                comparison_controls=d1.compare.checks(), guests=vms, independent_replay="pending receipt")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--first", action="store_true")
    mode.add_argument("--output", type=Path, help="empty output directory outside the evidence")
    args = parser.parse_args()
    root = args.evidence.resolve()
    if args.output:
        output = args.output.resolve()
        require(not output.is_relative_to(root) and not list(output.iterdir()), "empty output directory required")
    result = compute(root)
    if args.first:
        write(root/"report.json", result)
    else:
        # Read the initial report only after recomputing all three deployments.
        write(output/"recomputed.json", result)
        initial = read(root/"report.json")
        d1.match(initial, result)
        review.reject("report differs from replay", d1.match, dict(initial, deployment="failed"), result)
        first, second = digest(root/"report.json"), digest(output/"recomputed.json")
        require(first == second, "serialized report differs")
        write(output/"receipt.json", dict(id=uuid.uuid4().hex, manifest=result["manifest"],
              first=first, replay=second, differences=[], interpreter=digest(sys.executable),
              tool=digest(__file__), python=sys.version, rule=RULES,
              scope="D2 deployment replay only", comparison="identical"))
    for model, vm in result["guests"].items():
        print(model, vm["deployment"], vm["counts"],
              [r["kernels"] for r in vm["primary"] if r["phase"] == "F1"])
    print("Deployment report", digest(root/"report.json"))


if __name__ == "__main__":
    main()

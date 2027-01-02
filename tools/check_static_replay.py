#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Exercise deep M1 replay checks with isolated copies of real observations."""
import argparse
from pathlib import Path
import shutil
import sys
import tempfile
from unittest.mock import patch


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path, help="trusted M1 evidence, including frozen tools")
    work = parser.parse_args().evidence.resolve()
    sys.path.insert(0, str(work/"tools/static"))
    import static_replay as replay
    from review import read, require
    from upstream import digest

    def denied(reason, action, *args):
        try:
            action(*args)
        except ValueError as error:
            require(reason in str(error), str(error))
            print("Rejected", error)
        else:
            raise ValueError(f"accepted invalid evidence ({reason})")

    # Keep the package and its manifest unchanged. Supply each faulty copy
    # directly to the corresponding check, bypassing outer checksum failures.
    spec = replay.check_spec(work)
    report = replay.compute(work)
    first = read(work/"report.json")
    replay.d1.match(first, report)
    print("Source manifest", report["manifest"], "report", digest(work/"report.json"))
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        shutil.copytree(work/"tools", root/"tools")
        old = root/"tools/d1/compare.py"
        old.chmod(0o600)
        old.write_text("# superseded comparison tool\n")
        with patch.object(replay, "HERE", root/"tools/static"):
            denied("tool mismatch d1/compare.py", replay.check_spec, work)

        runs = {row["case"]: work/"runs"/row["id"] for row in report["requests"]
                if row["phase"] == "F1" and row["link"] == "B/webp"}
        t = read(runs["sharp"]/"trace.json")
        symbols = read(runs["sharp"]/"request.json")["symbols"]
        entries = replay.review.lifecycle(t, "F1")
        spans = replay.link.sections((work/"links/B/webp/link.map").read_text())
        replay.trace.calls(t, entries, symbols, spans)
        if spec["rules"] == "v0.7-M1-S/2":
            # The stack pointer on return is unchanged on AAPCS64 and
            # increases by eight on x86-64. Do not infer it from the host.
            wrong = "x86_64" if t["abi"] == "aarch64-linux-gnu" else "aarch64"
            denied("return pairing", replay.trace.calls, dict(t, abi=wrong+"-linux-gnu"),
                   entries, symbols, spans)
            other = dict(spec, machine=dict(spec["machine"], machine=wrong))
            denied("wrong executable architecture", replay.link.verify, work, other, "B", "webp", {})
        require(t["events"].pop()["kind"] == "return", "expected final return")
        denied("incomplete pair", replay.trace.calls, t, entries, symbols, spans)

        planes = runs["planes"]
        req = read(planes/"request.json")
        baseline = {}
        replay.outputs(work, req, planes, {}, baseline)
        damaged = bytearray((planes/"planes").read_bytes())
        damaged[25] ^= 1
        (root/"planes").write_bytes(damaged)
        denied("byte 25 U(0,0)", replay.outputs, work, req, root, {}, baseline)

    ids = [row["id"] for row in report["requests"]]
    duplicate = read(runs["sharp"]/"request.json")["id"]
    denied(f"duplicate ['{duplicate}']", replay.compare.requests, ids, ids + [duplicate])
    denied("report differs from replay", replay.d1.match, dict(first, application="S2"), report)
    require(replay.check_spec(work) == spec, "source evidence changed")


if __name__ == "__main__":
    main()

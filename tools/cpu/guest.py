# SPDX-License-Identifier: BSD-3-Clause
"""In-guest runner for frozen x86-64 M1 consumers. No compiler or SDK required."""
from pathlib import Path
import os
import shutil
import subprocess
import sys

ROOT = Path("/workspace")
D = ROOT/"d1-smoke"
S = ROOT/"m1-static"
sys.path[:0] = [str(S/"tools/d1"), str(S/"tools/static")]

import capture
import review
import s_link
import s_trace
from upstream import LIB, digest, inventory, require, write


def main():
    plan = review.read(ROOT/"plan.json")
    out = ROOT/"observations"
    out.mkdir()
    cpu = Path("/proc/cpuinfo").read_text()
    (out/"cpuinfo").write_text(cpu)
    (out/"kernel").write_text(Path("/proc/version").read_text())
    (out/"isa.json").write_bytes(subprocess.check_output(["/isa"]))
    avx = "avx2" in cpu.split()
    proof = review.read(out/"isa.json")
    require(proof["cpuid_avx2"] == avx and proof["vpaddd_sigill"] == (not avx), "ISA control")
    print("CPU control", proof, flush=True)
    require(plan["scripts"] == inventory(S/"tools") and plan["isa"] == digest("/isa"),
            "tool identity")
    require(plan["gdb"] == digest("/usr/bin/gdb") and plan["runner"] == digest(__file__),
            "guest executable identity")
    write(out/"inputs.json", inventory(ROOT/"pictures"))
    for stage in ("A", "B", "rollback"):
        print("Stage", stage, flush=True)
        source = ROOT/("rust" if stage == "B" else "original")
        if stage != "A":
            current = D/"dynamic/lib"/LIB
            shutil.copyfile(source, current.with_suffix(".next"))
            current.with_suffix(".next").replace(current)
        db = plan["dynamic"][stage]
        for name, identity in db["files"].items():
            actual = capture.identity(Path(identity["path"]))
            require(actual["sha256"] == identity["sha256"], "D " + name)
            db["files"][name] = actual
        (D/"runs"/stage).mkdir(parents=True)
        write(D/"runs"/stage/"binding.json", db)
        targets = {}
        for who in s_link.CLIENTS:
            key = ("B" if stage == "B" else "A")+"/"+who
            binding = plan["static"][key]
            actual = capture.identity(Path(binding["exe"]["path"]))
            require(actual["sha256"] == binding["exe"]["sha256"], "S " + who)
            binding["exe"] = actual
            targets[who] = binding
        write(out/(stage+".json"), targets)
        for i, (phase, who, mode, omit) in enumerate(plan["schedule"][stage]):
            print(stage, i, phase, mode, flush=True)
            record = capture.observe(D, db, i, phase, mode, omit)
            review.inspect(record, db, phase, mode, omit, avx)
            req = s_trace.request(plan, targets[who], stage, i, [phase, who, mode, omit])
            record = s_trace.collect(S, req)
            spans = s_link.sections((ROOT/(targets[who]["link"]+".map")).read_text())
            s_trace.inspect(record, req, targets[who], spans, avx)
        # Uninstrumented supplemental encodes. No inferred conversion counts.
        for path in sorted((ROOT/"pictures").glob("*.png")):
            dest = out/(stage+"-"+path.stem+".webp")
            cmd = [str(D/"dynamic/bin/cwebp"), "-quiet", "-q", "75", "-m", "4", "-sharp_yuv",
                   str(path), "-o", str(dest)]
            p = subprocess.run(cmd, env=capture.ENV, cwd=D, capture_output=True)
            write(dest.with_suffix(".json"), dict(argv=cmd, status=p.returncode, input=digest(path),
                  exe=digest(cmd[0]), library=digest(D/"dynamic/lib"/LIB), stderr=p.stderr.decode(),
                  output=digest(dest)))
            require(p.returncode == 0 and dest.stat().st_size > 20, "large encode")
    print("Verified guest run", flush=True)


if __name__ == "__main__":
    main()

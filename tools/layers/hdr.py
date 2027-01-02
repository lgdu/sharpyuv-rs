#!/usr/bin/env python3
"""Retain platform-specific HDR plane bytes separately from the original read-only run."""
from pathlib import Path
import json
import os
import shutil
import subprocess
import sys
import time
import zlib
from standalone import digest, inventory, pin, sha, write

work = Path(sys.argv[1]).resolve()
arm = work / 'data/arm'
supp = work / 'supplement'
supp.mkdir()
pin(0)
plan = json.loads((arm / 'plan.json').read_text())
assert inventory(arm / 'pre') == plan['files']
assert digest(work / 'manifest.json') == json.loads((work / 'seal.json').read_text())['manifest']
records = [row for row in map(json.loads, (arm / 'runs.jsonl').open()) if row[1] in ('pq', 'hlg')]
assert len(records) == 2
shutil.copyfile(__file__, supp / 'hdr.py')
write(supp / 'before.json', dict(created=time.time_ns(), script=digest(__file__),
      seal=digest(work / 'seal.json'), arch='aarch64', commands=[r[2] for r in records],
      expected={r[1]:r[8] for r in records}, purpose='separate plane capture, no timing replacement'))
for row in records:
    name = row[1]
    output = work / 'scratch' / (name + '.arm')
    assert not output.exists()
    p = subprocess.run(row[2], cwd=arm/'pre', env={'PLANES':str(output)},
                       text=True, capture_output=True, check=True)
    data = output.read_bytes()
    assert [p.returncode, p.stdout, p.stderr, sha(data), len(data)] == row[5:]
    (supp / (name + '.z')).write_bytes(zlib.compress(data, 1))
    write(supp / (name + '.json'), dict(sample=name, sha256=sha(data), command=row[2],
          stdout=p.stdout, stderr=p.stderr, status=p.returncode))
    print(name, sha(data), flush=True)
write(work/'supplement.json', dict(created=time.time_ns(), files=inventory(supp)))
for p in supp.iterdir():
    p.chmod(0o444)

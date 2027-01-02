# SPDX-License-Identifier: BSD-3-Clause
"""Extra cold-start compatibility tests in a runtime-only guest root, no instrumentation."""
import hashlib
import os
from pathlib import Path
import subprocess
import time
import json


def sha(f):
    return hashlib.sha256(Path(f).read_bytes()).hexdigest()


def enter():
    os.chroot('/static')
    os.chdir('/')


def inventory():
    return {str(p.relative_to('/static')):os.readlink(p) if p.is_symlink() else sha(p)
            for p in Path('/static').rglob('*') if p.is_file() or p.is_symlink()}


if 'StaticCPU=1' not in Path('/proc/cmdline').read_text():
    raise SystemExit('guest only')
out=Path('/results')
out.mkdir()
(out/'isa.json').write_bytes(subprocess.check_output(['/isa']))
record=dict(cpu=Path('/proc/cpuinfo').read_text(),uname=list(os.uname()),isa=sha('/isa'),
            python=sha('/usr/bin/python3'),code=sha(__file__),plan=sha('/jobs.json'),runs=[])
record["before"]=inventory()
for j in json.loads(Path('/jobs.json').read_bytes()):
    path=out/j['id']
    path.mkdir()
    Path('/static/out').mkdir()
    start=time.monotonic_ns()
    with (path/'stdout').open('xb') as stdout,(path/'stderr').open('xb') as stderr:
        p=subprocess.Popen(j['argv'],stdout=stdout,stderr=stderr,preexec_fn=enter,env={'LC_ALL':'C'})
        status=p.wait()
    Path('/static/out').rename(path/'files')
    record['runs'].append(dict(j,pid=p.pid,status=status,start=start,end=time.monotonic_ns()))
    print(j['id'],status,flush=True)
    if status:
        raise RuntimeError((path/'stderr').read_bytes())
record.update(tree=inventory())
(out/'guest.json').write_text(json.dumps(record,sort_keys=True))

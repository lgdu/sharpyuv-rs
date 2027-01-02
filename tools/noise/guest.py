# SPDX-License-Identifier: BSD-3-Clause
import json
import hashlib
import os
from pathlib import Path
import subprocess
import time

out=Path('/results')
out.mkdir()
root=json.loads(Path('/jobs.json').read_bytes())['root']
cwd=json.loads(Path('/build.json').read_bytes())['cwd']
args=['/usr/bin/gdb','-nx','-batch','-iex','set auto-load off','-iex','set debuginfod enabled off',
      '-iex','set sysroot '+root,'-iex',f'set exec-wrapper /enter {root} {cwd}','-x','/batch.py']
files=['/jobs.json','/build.json','/usr/bin/gdb','/usr/bin/python3','/batch.py','/guest.py',
       '/clock','/tools/d1/observe.py','/enter','/init']
machine=dict(uname=list(os.uname()),cpu=Path('/proc/cpuinfo').read_text(),command=args,
             files={f:hashlib.sha256(Path(f).read_bytes()).hexdigest() for f in files},
             start=time.monotonic_ns(),env={'PATH':'/usr/bin:/bin','SHELL':'/bin/sh','LC_ALL':'C'})
with (out/'gdb.log').open('wb') as log:
    machine['exit']=subprocess.call(args,stdout=log,stderr=log,env=machine['env'])
machine['stop']=time.monotonic_ns()
(out/'machine.json').write_text(json.dumps(machine))
assert (out/'done').exists() and machine['exit']==0

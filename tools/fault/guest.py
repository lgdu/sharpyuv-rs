# SPDX-License-Identifier: BSD-3-Clause
"""Observer VM. Swap only after all tracees and their GDB have exited."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import time
from itertools import groupby

def read(f):
    return json.loads(Path(f).read_text())

def dump(f,obj):
    Path(f).write_text(json.dumps(obj,separators=(',',':'))+'\n')

def digest(f):
    return hashlib.sha256(f.read_bytes()).hexdigest()

def tree():
    snapshot = {}
    for f in root.rglob('*'):
        path = '/'+str(f.relative_to(root))
        if f.is_symlink():
            snapshot[path] = {'link':os.readlink(f)}
        elif f.is_file():
            st=f.stat()
            k=(st.st_dev,st.st_ino,st.st_ctime_ns,st.st_size)
            if k not in cache:
                cache[k]=digest(f)
            snapshot[path]=dict(sha256=cache[k],dev=[os.major(st.st_dev),os.minor(st.st_dev)],inode=st.st_ino)
    return snapshot

import sys
sys.path.insert(0,'/suite')
from spec import bindings, need, ROOTS, SHARP

clock=time.monotonic_ns
cache={}
plan=read('/jobs.json')
b=read('/build.json')
cwd=b['cwd']
root=Path(plan['root'])
grade=plan['grade']
need('FaultVM=1' in Path('/proc/cmdline').read_text() and ROOTS[grade]==str(root),'guest only')
out=Path('/results')
out.mkdir()
dump(out/'machine.json',dict(uname=list(os.uname()),cpu=Path('/proc/cpuinfo').read_text(),
     plan=digest(Path('/jobs.json')),build=digest(Path('/build.json')),gdb=digest(Path('/usr/bin/gdb')),
     observer=digest(Path('/tools/d1/observe.py')),wrapper=digest(Path('/enter')),
     suite={k.name:digest(k) for k in Path('/suite').glob('*.py')},
     interpreter=digest(Path(sys.executable)),python=sys.version,boot=Path('/proc/cmdline').read_text()))
last='A'
for stage,seq in groupby(plan['jobs'],lambda j:j['stage']):
    group=list(seq)
    print(stage,len(group),clock()//1000000,flush=True)
    p=group[0]['provider']
    if p!=last:
        for who in (['sharp'] if grade!='S1' else ['direct','webp','client']):
            dst=Path(str(root)+b[p][who]['path'])
            tmp=Path('/incoming')
            shutil.copy('/providers/'+p+'/'+who,tmp)
            tmp.replace(dst)
        last=p
    before=tree()
    for j in group:
        syms,aux=bindings(b,grade,j)
        j.update(root=str(root),first_kernel=j['mode']=='hundred',symbols=syms,aux=aux,omit='residue' if j['phase']=='F0' and
                 j['mode']=='one' else '',kernels=[s['fn'] for s in syms if not
                 s['fn'].startswith(('SharpYuv','WebP')) or s['fn'].startswith('SharpYuvUpdate')])
        need(before[j['argv'][0]]['sha256']==j['exe'],'consumer')
    dump('/batch.json',group)
    args=['/usr/bin/gdb','-nx','-batch','-iex','set auto-load off','-iex','set debuginfod enabled off',
          '-iex','set sysroot '+str(root),'-iex',f'set exec-wrapper /enter {root} {cwd}','-x','/suite/inject.py']
    start=clock()
    log=out/(stage+'.log')
    with log.open('x') as stream:
        status=subprocess.run(args,stdout=stream,stderr=stream,env={'PATH':'/usr/bin:/bin','SHELL':'/bin/sh','LC_ALL':'C'}).returncode
    if status or not Path('/done').exists():
        print(log.read_text()[-1200:],flush=True)
        raise RuntimeError(stage+' batch')
    Path('/done').rename(out/(stage+'.ok'))
    stop=clock()
    after=tree()
    need(before==after,'install changed')
    dump(out/(stage+'.json'),dict(before=before,after=after,command=args,start=start,stop=stop,status=status,
                                     ids=[j['id'] for j in group]))
print('done',clock()//1000000)

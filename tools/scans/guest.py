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

clock=time.monotonic_ns
cache={}
plan=read('/jobs.json')
b=read('/build.json')
cwd=b['cwd']
root=Path(plan['root'])
out=Path('/results')
out.mkdir()
dump(out/'machine.json',dict(uname=list(os.uname()),cpu=Path('/proc/cpuinfo').read_text(),
     plan=digest(Path('/jobs.json')),build=digest(Path('/build.json')),gdb=digest(Path('/usr/bin/gdb')),
     observer=digest(Path('/tools/d1/observe.py')),batch=digest(Path('/batch.py')),wrapper=digest(Path('/enter'))))
last='A'
for (stage,phase),seq in groupby(plan['jobs'],lambda r:(r['stage'],r['phase'])):
    label=stage+'-'+phase
    group=list(seq)
    print(label,len(group),clock()//1000000,flush=True)
    p=group[0]['case']['provider']
    dyn=group[0]['case']['grade']!='S1'
    if p!=last:
        for name in (['sharp'] if dyn else ['direct','webp']):
            dst=Path(str(root)+b[p][name]['path'])
            tmp=Path('/incoming')
            shutil.copy('/providers/'+p+'/'+name,tmp)
            tmp.replace(dst)
        last=p
    before=tree()
    for job in group:
        who=job['case']['consumer']
        if who=='client' and not dyn:
            symbols=read('/F0-symbols.json')
        else:
            symbols=b[p]['sharp' if dyn else who]['symbols']
        if dyn and who not in ('direct','client'):
            symbols=symbols+b['shared']['libwebp.so.7.2.0']['symbols']
        job.update(root=str(root),symbols=symbols,omit=job.get('omit',''),first_kernel=True,
                   kernels=[s['fn'] for s in symbols if not s['fn'].startswith(('SharpYuv','WebP'))
                            or s['fn'].startswith('SharpYuvUpdate')])
        assert before[job['argv'][0]]['sha256']==job['exe']
        assert before[cwd+'/inputs/'+job['case']['input']]['sha256']==job['case']['digest']
    dump('/batch.json',group)
    args=['/usr/bin/gdb','-nx','-batch','-iex','set auto-load off','-iex','set debuginfod enabled off',
          '-iex','set sysroot '+str(root),'-iex',f'set exec-wrapper /enter {root} {cwd}','-x','/batch.py']
    start=clock()
    commands=[args]
    if stage=='overlap':
        assert len(group)==2
        commands=[args[:-2]+['-iex',f'set $lane={i}']+args[-2:] for i in range(2)]
    processes=[]
    for i,cmd in enumerate(commands):
        suffix='' if len(commands)==1 else str(i)
        with (out/(label+suffix+'.log')).open('w') as log:
            processes.append((suffix,subprocess.Popen(cmd,stdout=log,stderr=log,
                              env={'PATH':'/usr/bin:/bin','SHELL':'/bin/sh','LC_ALL':'C'})))
    for suffix,process in processes:
        if process.wait()!=0:
            raise RuntimeError(label+suffix)
        Path('/done'+suffix).rename(out/(label+suffix+'.ok'))
    stop=clock()
    after=tree()
    assert before==after
    dump(out/(label+'.json'),dict(before=before,after=after,command=args,commands=commands,
                                  start=start,stop=stop,ids=[r['id'] for r in group]))
print('done',clock()//1000000)

#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Only native Linux. Run in a private user and mount namespace."""
import concurrent.futures
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from prepare_native import sha,need,files,layout,put,read,GRADES
from plan import environment

e=Path(sys.argv[1]).resolve()
block=sys.argv[2]
pre=e/'pre'
a=os.uname().machine
cfg=read(e/'approval.json')
need(cfg['architecture']==a and a in ('x86_64','aarch64') and os.geteuid()==0,'native run namespace')
need(not any(k in os.environ for k in ('LD_PRELOAD','LD_AUDIT')),'injections')
need(cfg['inputs']==files(pre) and cfg['links']=={str(p.relative_to(pre)):os.readlink(p)
     for p in pre.rglob('*') if p.is_symlink()},'frozen inputs')
need(all(sha(Path(k))==v for k,v in cfg['tools'].items()),'tool drift')
need(cfg['machine']['boot']==environment()['boot'],'machine changed')
path=e/'raw'/block
path.mkdir(parents=True)
(e/'raw/blobs').mkdir(exist_ok=True)
approval=sha(e/'approval.json')
if block!='functional':
    token=e/('functional.json' if block=='noise' else 'lock.json')
    need(read(token)['approval']==approval and not token.stat().st_mode & 0o222,'missing admission')
else:
    token=e/'approval.json'
put(path/'before.json',dict(approval=approval,gate=sha(token),host=environment()))


def lane(g):
    run=e.parent/('work-'+e.name)/block/g
    results=path/g
    results.mkdir()
    run.mkdir(parents=True)
    root=run/'root'
    layout(pre,root,a,g)
    if block!='functional' and g=='S1':
        (run/'normal').replace(root/read(pre/'build.json')['cwd'][1:]/'upstream/client')
    cwd=read(pre/'build.json')['cwd']
    cmd=[shutil.which('gdb'),'-nx','-batch','-iex','set auto-load off','-iex','set debuginfod enabled off',
         '-iex','set sysroot '+str(root),'-iex',f'set exec-wrapper {pre/a/"enter"} {root} {cwd}',
         '-x',str(pre/'batch.py')]
    env=dict(PATH='/usr/bin:/bin',SHELL='/bin/sh',LC_ALL='C',NATIVE_WORK=str(run),
             NATIVE_DIR=str(e),NATIVE_GRADE=g,NATIVE_BLOCK=block)
    for k in ('LD_LIBRARY_PATH','GDB_DATA_DIRECTORY'):
        if k in os.environ:
            env[k]=os.environ[k]
    start=time.monotonic_ns()
    with (results/'gdb.log').open('xb') as log:
        proc=subprocess.Popen(cmd,env=env,stdout=log,stderr=log,cwd=run)
        code=proc.wait()
    put(results/'session.json',dict(pid=proc.pid,cmd=cmd,env=env,start=start,stop=time.monotonic_ns(),
                                    status=code,root=str(root),grade=g,block=block))
    need(not code and (results/'exit.json').exists(),'incomplete '+g)
    print(g,block,'captured',flush=True)
    shutil.rmtree(run)


grades=sys.argv[3:] or GRADES
with concurrent.futures.ThreadPoolExecutor(max_workers=3 if len(cfg['machine']['affinity'])>=5 else 1) as pool:
    list(pool.map(lane,grades))
put(path/'after.json',dict(approval=approval,gate=sha(token),host=environment()))

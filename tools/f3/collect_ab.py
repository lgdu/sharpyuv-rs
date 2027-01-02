# SPDX-License-Identifier: BSD-3-Clause
"""Two precommitted blocks on the two A/A CPU sets, with a barrier between blocks."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile
import time

here=Path(__file__).resolve().parent
e=here.parent
origin=e.parent/'origin'
old=origin/'evidence'
sys.path[:0]=[str(here),str(old/'noise')]
from prepare_ab import ARCHES,GRADES,BLOCKS,chain,need,read,sha,put,LOCK,MANIFEST
from acquire import collect,tools,tree
from rules_ab import PLAN,provider,schedule,POLICY,sequence


def inspect_host():
    predecessor=read(old/'before.json')
    curr=dict(tools=tools(),cpu=Path('/proc/cpuinfo').read_text(),kernel=list(os.uname()),
              quota=Path('/sys/fs/cgroup/cpu.max').read_text(),affinity=sorted(os.sched_getaffinity(0)),
              python=sys.version)
    for k,v in curr.items():
        need(predecessor[k]==v,'A/A environment drift '+k)
    return dict(curr,ns=time.time_ns(),usage=Path('/sys/fs/cgroup/cpu.stat').read_text())


def check(root,expected):
    for k,v in expected.items():
        f=root/k
        need(not f.is_symlink() and [f.stat().st_size,sha(f)]==v,'changed file '+k)


def freeze():
    cfg=chain(origin)
    need(cfg['policy']==POLICY and PLAN['primary']==POLICY['primary'],'rule mismatch')
    check(old,read(old/'manifest.json'))
    check(origin/'reviewer',read(origin/'reviewer/approval.json')['files'])
    for a in ARCHES:
        for g in GRADES:
            label=a+'-'+g
            jobs=read(e/'expected'/(label+'.json'))
            need([j['id'] for j in jobs if j['stage']!='F0']==list(schedule(g)),'schedule')
            for j in jobs:
                if j['phase']!='F3':
                    continue
                p=provider(j['stage'])
                name=j['mode']
                case=cfg['groups'][label]['cases'][name]
                need(j['case']['provider']==p and [list(x) for x in sequence(name)]==case['sequence']
                     and case['references'][p+'-F2-'+name]['program']==j['exe'],'slot')
    approved=inspect_host()
    put(e/'approval.json',dict(policy=PLAN,lock=LOCK,parent=MANIFEST,program=sys.executable,
        python=sys.version,files=tree(e),tools=approved['tools'],ns=time.time_ns(),
        affinity=read(old/'approval.json')['affinity']))
    for f in e.rglob('*'):
        if f.is_file():
            f.chmod(f.stat().st_mode&~0o222)
    print('approved',sha(e/'approval.json'),flush=True)


def lane(a,block,work):
    cpus=read(e/'approval.json')['affinity'][a]
    os.sched_setaffinity(0,cpus)
    for g in GRADES:
        label=a+'-'+g
        with tempfile.TemporaryDirectory(prefix=block+'-'+label+'-',dir=work) as tmp:
            p=Path(tmp)
            run=p/label
            cmd=[shutil.which('taskset'),'-c',','.join(map(str,cpus)),sys.executable,'-B',
                 str(e/'harness/matrix/vm.py'),str(e),tmp,a,g,'F3-'+block]
            begin=time.time_ns()
            print(block,label,'start',begin,flush=True)
            with (p/(label+'.log')).open('xb') as log:
                proc=subprocess.Popen(cmd,stdout=log,stderr=log)
                mask=sorted(os.sched_getaffinity(proc.pid))
                proc.wait()
            stop=time.time_ns()
            if proc.returncode or 'Matrix exit=0' not in (p/(label+'.log')).read_text(errors='replace'):
                shutil.copy(p/(label+'.log'),work/(block+label+'.failed'))
                if (run/'results').is_dir():
                    shutil.copytree(run/'results',work/(block+label+'.partial'))
                raise ValueError('capture failed '+label)
            dst=collect(run,label,e/block)
            vm=read(dst/'vm.json')
            masks=vm['samples']
            need(len(masks)>=2 and all(m==cpus for item in masks for m in item['threads'].values()),'QEMU affinity')
            need(sha(run/'boot.cpio')==vm['files'][str(run/'boot.cpio')],'boot drift')
            put(dst/'host.json',dict(command=cmd,mask=mask,samples=masks,start=begin,stop=stop,block=block,
                status=proc.returncode,boot=sha(run/'boot.cpio'),approval=sha(e/'approval.json')))
            print(block,label,'collected',round((stop-begin)/1e9),flush=True)


def seal(path):
    files=tree(path)
    put(path/'manifest.json',files)
    put(path/'seal.json',dict(closed=time.time_ns(),approval=sha(e/'approval.json'),
        manifest=sha(path/'manifest.json'),files=len(files),key='<block>/raw/<arch-grade>/<run>/receipt.json'))
    for f in path.rglob('*'):
        if f.is_file() and f.stat().st_mode&0o222:
            f.chmod(f.stat().st_mode&~0o222)
    print(path.name,'sealed',len(files),sha(path/'manifest.json'),flush=True)


if __name__=='__main__':
    work=Path(sys.argv[1]).resolve()
    work.mkdir()
    freeze()
    for block in BLOCKS:
        check(e,read(e/'approval.json')['files'])
        put(e/block/'before.json',inspect_host())
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(lambda a:lane(a,block,work),ARCHES))
        put(e/block/'after.json',inspect_host())
        check(e,read(e/'approval.json')['files'])
        seal(e/block)
    seal(e)

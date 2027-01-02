#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Collect the remaining independent guests with bounded memory on the TCG host."""
from setup import *


def ivy(w):
    v=w/'series'
    dest=w/'ivy'
    lock=read(v/'freeze.json')
    for key in lock['files']:
        if key.startswith('aarch64/'):
            continue
        check(v/key,v,lock['files'])
        copy(v/key,dest/key)
    for k in ('acceptance/sequence.py','fault/provenance.py','recheck/queue.py','recheck/setup.py'):
        copy(TOOLS/k,dest/'tools'/k)
    item=lock['guest']['x86_64']
    item['command']=['IvyBridge' if s=='Haswell-noTSX' else s for s in item['command']]
    need(item['command'].count('IvyBridge')==1,'IvyBridge')
    put(dest/'freeze.json',dict(lock,version='M3-P1-106-Ivy',time_ns=time.time_ns(),files=inventory(dest)))
    print('Ivy',digest(dest/'freeze.json'))


def jobs(w):
    for a in ARCH:
        for g in ('S1','D1','D2'):
            yield 'fault-'+a+'-'+g,[w/'fault/tools/fault/launch.py',w/'fault',w/'fault-vm',a,g]
    for model in ('Haswell-noTSX','cortex-a72','IvyBridge'):
        arm=model=='cortex-a72'
        for g in ('D2','D1'):
            key=g+'-'+model
            yield key,[w/'extra/tools/d2/stage.py',w/'extra/roots'/ARCH[int(arm)],
                  W/'arch'/('guest' if arm else 'xguest'),w/'deploy-vm'/key,model,'--grade',g]
    for v in ('series','ivy'):
        for a in (ARCH if v=='series' else ARCH[:1]):
            for g in ('D1','D2','S1'):
                yield v+'-'+a+'-'+g,[w/v/'tools/recheck/queue.py','collect',w,a,g] if v=='ivy' else [
                    w/v/'tools/acceptance/collect.py','collect',w/v,w/v/'raw',a,g]
    yield 'static-cpu',[w/'series/tools/acceptance/cpu_extra.py',w/'series',w]


def running(w):
    # Account for other suites already booted on this validation host.
    return sum('qemu-system-' in line and str(w) in line for line in
               subprocess.check_output(['ps','-C','qemu-system-x86_64','-C','qemu-system-aarch64',
                                        '-o','args='],text=True).splitlines())


def queue(w,skip):
    out=w/'queue'
    out.mkdir(exist_ok=True)
    todo={key:args for key,args in jobs(w) if key not in skip}
    active={}
    failed=[]
    while todo or active:
        for key,p in list(active.items()):
            if p.poll() is not None:
                print(key,p.returncode,time.ctime(),flush=True)
                if p.returncode:
                    failed.append(key)
                del active[key]
        if todo and len(active)<5:
            try:
                n=running(w)
            except subprocess.CalledProcessError as ex:
                if ex.returncode!=1:
                    raise
                n=0
            size=int(Path('/sys/fs/cgroup/memory.stat').read_text().split()[1])
            if n<11 and size<10.3*1024**3:
                name=next(iter(todo))
                args=todo.pop(name)
                with (out/(name+'.log')).open('xb') as log:
                    print('launch',name,time.ctime(),flush=True)
                    active[name]=subprocess.Popen(['/usr/bin/python3','-B',*args],stdout=log,stderr=log)
                time.sleep(30)
                continue
        if active or todo:
            time.sleep(15)
    need(not failed,str(failed))


if __name__=='__main__':
    mode=sys.argv[1]
    w=Path(sys.argv[2]).resolve()
    if mode=='ivy':
        ivy(w)
    elif mode=='collect':
        sys.path.insert(0,str(TOOLS/'acceptance'))
        import collect
        collect.launch.ARCH['x86_64']='ivy3'
        v=w/'ivy'
        collect.collect(v,v/'raw',*sys.argv[3:])
    elif mode=='run':
        queue(w,set(sys.argv[3:]))

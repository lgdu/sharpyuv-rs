# SPDX-License-Identifier: BSD-3-Clause
"""Two disjoint host CPU sets, one VM per set at a time. No QEMU networking."""
from concurrent.futures import ThreadPoolExecutor
import ctypes
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from prepare import ARCH,GRADES,ROOT,SCAN,RECEIPT,need,put,read,sha,tree

e=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(e/'scan/tools/matrix'),str(e/'scan/scans')]
from roster import decode
from protocol import PAIRS,NAMES,SHAPES,DIRECT,sequence,cover
from archive import blob


def tools():
    keys={sys.executable,'/usr/bin/cc','/workspace/arch/armcc','/lib/x86_64-linux-gnu/libc.so.6',
          '/lib64/ld-linux-x86-64.so.2'}
    keys.update(shutil.which(k) for k in ('find','bash','cpio','tar','zstd','taskset','nm','readelf',
                                         'aarch64-linux-gnu-gcc-14'))
    for a in ARCH:
        src=ROOT/'m2'/('arm3' if a==ARCH[1] else 'has3')
        args=read(src/'raw/vm.json')['command']
        keys.update([args[0],args[args.index('-kernel')+1]])
        keys.update(str(src/'initrd/usr/bin'/k) for k in ('gdb','python3'))
    return {k:sha(Path(k)) for k in sorted(keys)}


def freeze():
    s=e/'scan'
    need(sha(s/'manifest.json')==SCAN and sha(e/'scan-receipt.json')==RECEIPT,'previous capture')
    prev=read(s/'manifest.json')
    for a in ARCH:
        for name in ['sdk.tar.gz','libwebp.a','cwebp','libwebp.so.7.2.0',
                     'A/libsharpyuv.a','B/libsharpyuv.a','A/libsharpyuv.so.0.1.2','B/libsharpyuv.so.0.1.2']:
            need(sha(e/a/name)==prev[a+'/'+name][1],'library replacement')
        for g in GRADES:
            cover(g,[j['id'] for j in read(e/'expected'/(a+'-'+g+'.json')) if j['stage']!='F0'])
    put(e/'approval.json',dict(version='M3-AA-v0.7.3',python=sys.version,program=sys.executable,
        pairs=PAIRS,order='LR RL LR RL LR RL',affinity={'x86_64':[0,1],'aarch64':[2,3]},
        clocks='CLOCK_MONOTONIC',parent=SCAN,tools=tools(),files=tree(e),ns=time.time_ns()))
    for f in e.rglob('*'):
        if f.is_file():
            f.chmod(f.stat().st_mode&~0o222)
    print('approval',sha(e/'approval.json'),flush=True)


def environment():
    cfg=read(e/'approval.json')
    actual=tools()
    need(cfg['tools']==actual and cfg['python']==sys.version,'tool drift')
    for f,(n,h) in cfg['files'].items():
        need((e/f).stat().st_size==n and sha(e/f)==h,'input drift '+f)
    return dict(ns=time.time_ns(),approval=sha(e/'approval.json'),tools=actual,python=sys.version,
                kernel=list(os.uname()),cpu=Path('/proc/cpuinfo').read_text(),
                affinity=sorted(os.sched_getaffinity(0)),quota=Path('/sys/fs/cgroup/cpu.max').read_text(),
                usage=Path('/sys/fs/cgroup/cpu.stat').read_text())


def collect(run,label,base):
    data=run/'results'
    dst=base/'raw'/label
    dst.mkdir(parents=True)
    (dst/'blobs').mkdir()
    for f in ('vm.json','jobs.json'):
        shutil.copy(run/f,dst)
    shutil.copy(run.parent/(label+'.log'),dst/'console.log')
    for f in data.iterdir():
        if f.is_file():
            shutil.copy(f,dst)
    decoder=ctypes.CDLL(str(e/'scan/decoder.so'))
    decoded={}
    for j in read(run/'jobs.json')['jobs']:
        d=data/j['id']
        sub=dst/j['id']
        sub.mkdir()
        for f in d.iterdir():
            if f.name!='output':
                shutil.copy(f,sub)
        payload=(d/'output').read_bytes()
        refs=[]
        if j['stage']=='F0':
            refs.append(dict(output=blob(dst,payload)))
        else:
            mode=j['mode']
            import json
            rows=[json.loads(r) for r in (d/'stdout').read_bytes().splitlines()]
            pos=0
            for i,(k,_,_) in enumerate(sequence(mode)):
                length=len(payload) if mode in NAMES else rows[i]['size']
                raw=payload[pos:pos+length]
                need(raw and len(raw)==length,'incomplete output')
                pos+=length
                ref=dict(output=blob(dst,raw))
                if mode not in DIRECT:
                    key=(k,*ref['output'])
                    if key not in decoded:
                        decoded[key]=blob(dst,decode(raw,*SHAPES[k],decoder))
                    ref['rgba']=decoded[key]
                refs.append(ref)
            need(pos==len(payload),'surplus output')
        put(sub/'receipt.json',dict(id=j['id'],sha256=sha(d/'output'),bytes=len(payload),records=refs))
    need(sorted(p.name for p in data.iterdir() if p.is_dir())==sorted(j['id'] for j in read(run/'jobs.json')['jobs']),
         'unplanned raw records')
    return dst


def lane(a):
    cpus=read(e/'approval.json')['affinity'][a]
    os.sched_setaffinity(0,cpus)
    for g in GRADES:
        label=a+'-'+g
        with tempfile.TemporaryDirectory(prefix=label+'-',dir=work) as tmp:
            p=Path(tmp)
            run=p/label
            cmd=[shutil.which('taskset'),'-c',','.join(map(str,cpus)),sys.executable,'-B',
                 str(e/'harness/matrix/vm.py'),str(e),tmp,a,g,'noise']
            begin=time.time_ns()
            with (p/(label+'.log')).open('xb') as log:
                proc=subprocess.Popen(cmd,stdout=log,stderr=log)
                mask=sorted(os.sched_getaffinity(proc.pid))
                proc.wait()
            stop=time.time_ns()
            if proc.returncode or 'Matrix exit=0' not in (p/(label+'.log')).read_text(errors='replace'):
                shutil.copy(p/(label+'.log'),work/(label+'.failed'))
                if (run/'results').is_dir():
                    shutil.copytree(run/'results',work/(label+'.partial'))
                raise ValueError('capture failed '+label)
            dst=collect(run,label,e)
            vm=read(dst/'vm.json')
            masks=vm['samples']
            need(len(masks)>=2 and all(m==cpus for item in masks for m in item['threads'].values()),'QEMU affinity')
            need(sha(run/'boot.cpio')==vm['files'][str(run/'boot.cpio')],'boot drift')
            put(dst/'host.json',dict(command=cmd,mask=mask,samples=masks,start=begin,stop=stop,
                status=proc.returncode,boot=sha(run/'boot.cpio'),approval=sha(e/'approval.json')))
            print(label,'collected',round((stop-begin)/1e9),flush=True)


if __name__=='__main__':
    work=Path(sys.argv[1]).resolve()
    work.mkdir()
    freeze()
    put(e/'before.json',environment())
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(lane,ARCH))
    put(e/'after.json',environment())
    files=tree(e)
    put(e/'manifest.json',files)
    put(e/'seal.json',dict(closed=time.time_ns(),approval=sha(e/'approval.json'),manifest=sha(e/'manifest.json'),
                          files=len(files),key='raw/<arch-grade>/<run>/receipt.json => raw/<arch-grade>/blobs'))
    for f in e.rglob('*'):
        if f.is_file():
            f.chmod(f.stat().st_mode&~0o222)
    print('sealed',len(files),sha(e/'manifest.json'),flush=True)

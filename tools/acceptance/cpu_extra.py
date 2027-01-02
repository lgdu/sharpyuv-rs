# SPDX-License-Identifier: BSD-3-Clause
"""Exercise the identical new x86-64 static applications with AVX2 present and unavailable."""
from pathlib import Path
import os
import shutil
import subprocess
import sys
import time
from tempfile import TemporaryDirectory

HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE),str(HERE.parent/'fault')]
from spec import need,sha,digest,read,write

W=Path('/workspace')
MODELS={'Haswell-noTSX':'has3','IvyBridge':'ivy3'}
DIMS=['1x1','4x2','3x17','17x3','4x4','5x5','768x512']


def plan():
    jobs=[]
    for p in ['A','B']:
        def add(app,case,*args):
            jobs.append(dict(id=p+'-'+app+'-'+case,argv=['/'+p+'-'+app,*args]))
        for size in DIMS:
            pic='kodim01' if size=='768x512' else size
            for exe,op in [('direct','convert'),('webp','encode')]:
                add(exe,pic,op,'main',*size.split('x'),'/'+pic+'.rgba','/out/result')
        for exe in ['assertions','ndebug']:
            add(exe,'grid')
        for exe,op in [('fault-c','options'),('fault-webp','encode'),('series','series')]:
            add(exe,'valid',op,'valid','/trio.rgba','/out')
    return jobs


def files(e,root=None):
    m=root/'matrix' if root else W/'matrix/e'
    grid=root/'grid' if root else W/'grid/e'
    fault=root/'fault' if root else W/'fault-final/e'
    result={'trio.rgba':e/'trio.rgba'}
    for size in DIMS:
        key=('kodim01' if size=='768x512' else size)+'.rgba'
        result[key]=m/'inputs'/key
    for p in ('A','B'):
        for name,root,exe in [('direct',m,'direct'),('webp',m,'webp'),('assertions',grid,'assertions'),
                              ('ndebug',grid,'ndebug'),('fault-c',fault,'direct'),('fault-webp',fault,'webp'),
                              ('series',e,'webp')]:
            result[p+'-'+name]=root/'x86_64'/p/exe
    return result


def run(e,root=None):
    cpu=e/'cpu'
    cpu.mkdir()
    guest=HERE/'cpu_guest.py'
    isa=W/'arch/cpu/raw/isa'
    fixed=files(e,root)
    for f in (guest,HERE/'cpu_extra.py',isa):
        shutil.copyfile(f,cpu/f.name)
    inputs={k:digest(v) for k,v in fixed.items()}
    write(cpu/'jobs.json',plan())
    configs={}
    for model,env in MODELS.items():
        root=W/'m2'/env
        command=read(root/'raw/vm.json')['command']
        configs[model]=dict(argv=[v.replace(str(root),'{run}').replace('panic=-1','panic=-1 StaticCPU=1')
                                  for v in command],python=digest(root/'initrd/usr/bin/python3'),
                            tools={p:digest(p) for p in [command[0],command[command.index('-kernel')+1],
                                   command[command.index('-bios')+1],shutil.which('cpio')]})
    write(cpu/'lock.json',dict(frozen=time.time_ns(),inputs=inputs,models=configs,
          scripts={p.name:digest(p) for p in cpu.iterdir()}))
    for model,env in MODELS.items():
        dst=cpu/model
        dst.mkdir()
        with TemporaryDirectory(dir=dst) as tmp:
            vm=Path(tmp)
            tree=vm/'initrd'
            shutil.copytree(W/'m2'/env/'initrd',tree,symlinks=True)
            target=tree/'static'
            (tree/'target').rename(target)
            (target/'workspace').rename(tree/'other')
            (tree/'suite').mkdir()
            shutil.copyfile(guest,tree/'suite/guest.py')
            shutil.copyfile(HERE.parent/'fault/init',tree/'init')
            shutil.copyfile(isa,tree/'isa')
            (tree/'isa').chmod(0o755)
            shutil.copyfile(cpu/'jobs.json',tree/'jobs.json')
            for name,f in fixed.items():
                shutil.copyfile(f,target/name)
                (target/name).chmod(0o755)
            args=[v.replace('{run}',tmp) for v in configs[model]['argv']]
            with (vm/'boot.cpio').open('xb') as stream:
                subprocess.run(['bash','-o','pipefail','-c','find . -print0 | cpio -0 -o -H newc --quiet --owner=0:0'],
                               cwd=tree,stdout=stream,check=True)
            with (vm/'out.tar').open('xb') as file:
                file.truncate(64*1024**2)
            start=time.time_ns()
            with (dst/'console.log').open('xb') as stream:
                status=subprocess.run(args,stdout=stream,stderr=stream).returncode
            write(dst/'vm.json',dict(argv=args,start=start,end=time.time_ns(),status=status,boot=digest(vm/'boot.cpio')))
            subprocess.run(['tar','xf',vm/'out.tar'],cwd=dst,check=True)
            need(not status and 'Fault exit=0' in (dst/'console.log').read_text(),'guest '+model)
            print(model,'OK',flush=True)


if __name__=='__main__':
    run(Path(sys.argv[1]).resolve(),Path(sys.argv[2]).resolve() if len(sys.argv)>2 else None)

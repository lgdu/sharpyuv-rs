# SPDX-License-Identifier: BSD-3-Clause
"""Issue two series of six networkless VM boots. Never part of offline verification."""
from concurrent.futures import ThreadPoolExecutor
import ctypes
import shutil
import subprocess
import sys
import time
from pathlib import Path
from sites import ARCHES, GRADES, need, read, put, sha
from prepare import tree

e=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(e/'tools/matrix'))
import archive
import review6


def flight():
    approved=read(e/'approval.json')
    binaries={name:sha(Path(name)) for name in approved['binaries']}
    need(binaries==approved['binaries'] and sys.version==approved['python'],'host tool change')
    for name,(size,digest) in approved['approved'].items():
        need(sha(e/name)==digest and (e/name).stat().st_size==size,'approved inputs '+name)
    return dict(approval=sha(e/'approval.json'),python=sys.version,exe=sys.executable,
                binaries=binaries,time=time.time_ns())


def launch(label):
    a,g=label.split('-')
    with (work/(label+'.log')).open('xb') as log:
        subprocess.run([sys.executable,'-B',str(e/'tools/matrix/vm.py'),str(e),str(work),a,g,mode],
                       check=True,stdout=log,stderr=log)
    root=work/label
    need('Matrix exit=0' in (work/(label+'.log')).read_text(errors='replace'),'VM exit '+label)
    vm=read(root/'vm.json')
    image=root/'boot.cpio'
    need(sha(image)==vm['files'][str(image)],'boot image drift')
    snap=read(root/'results/machine.json')
    for name,k in [('batch.py','batch'),('tools/d1/observe.py','observer'),('usr/bin/gdb','gdb')]:
        need(sha(root/'initrd'/name)==snap[k],'guest file '+name)
    files={name:sha(root/'initrd'/name) for name in ['guest.py','init','usr/bin/python3']}
    put(e/'boots'/mode/(label+'.json'),dict(files=files,boot=sha(image),plan=vm['plan'],vm=sha(root/'vm.json')))
    if mode=='screen':
        dest=e/mode/label
        shutil.copytree(root/'results',dest/'results')
        for name in ['jobs.json','vm.json']:
            shutil.copy(root/name,dest)
        shutil.copy(work/(label+'.log'),dest/'console.log')
        review6.preflight(e,a,g)
    print(mode,label,'complete',flush=True)


def seal():
    files=tree(e)
    for f in e.rglob('*'):
        if f.is_file():
            f.chmod(f.stat().st_mode & ~0o222)
    put(e/'manifest.json',files)
    (e/'manifest.json').chmod(0o400)
    put(e/'seal.json',dict(manifest=sha(e/'manifest.json'),approval=sha(e/'approval.json'),
        files=len(files),closed=time.time_ns(),paths='raw/<architecture-grade>/<request>/receipt.json -> blobs/<sha256>'))
    (e/'seal.json').chmod(0o400)
    print('sealed',sha(e/'manifest.json'),len(files),flush=True)


if __name__=='__main__':
    labels=[a+'-'+g for a in ARCHES for g in GRADES]
    put(e/'before.json',flight())
    for mode in ('screen','scan'):
        work=Path(sys.argv[1]).resolve()/mode
        work.mkdir(parents=True)
        with ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(launch,labels))
        if mode=='screen':
            put(e/'qualified.json',flight())
    decoder=ctypes.CDLL(str(e/'decoder.so'))
    for label in labels:
        archive.collect(e,work,label,decoder)
    put(e/'after.json',flight())
    seal()

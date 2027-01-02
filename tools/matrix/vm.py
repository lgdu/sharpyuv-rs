# SPDX-License-Identifier: BSD-3-Clause
"""Rehydrate the M1 layout with M2's matching runtime and observer appliances."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

HERE=Path(__file__).resolve().parent
W=Path('/workspace')

def sha(f):
    with f.open('rb') as src:
        return hashlib.file_digest(src,'sha256').hexdigest()

def write(f,data):
    f.write_text(json.dumps(data,indent=2,sort_keys=True)+'\n')

def launch(e,work,arch,grade,scope):
    arm=arch=='aarch64'
    b=json.loads((e/arch/'build.json').read_text())
    cwd=b['cwd']
    if scope=='screen':
        import schedule
        jobs=schedule.calibration(e,arch,grade)+schedule.cases(e,arch,grade,scope)
    else:
        jobs=json.loads((e/'expected'/(arch+'-'+grade+'.json')).read_text())
    run=work/(arch+'-'+grade)
    run.mkdir(parents=True)
    src=W/'m2'/('arm3' if arm else 'has3')
    base=run/'initrd'
    shutil.copytree(src/'initrd',base,symlinks=True)
    key={'D1':'installed','D2':'target','S1':'static'}[grade]
    root=base/key
    if root!=base/'target':
        (base/'target').rename(root)
    target=root/cwd[1:]
    if grade=='D1':
        parent=W/('arch/verified/arm-static' if arm else 'm2/verified/x86')/'d1'
        shutil.copytree(parent/'dynamic',target/'dynamic',dirs_exist_ok=True,symlinks=True,
                        ignore=shutil.ignore_patterns('*.so','*.so.*'))
        for f in (parent/'dynamic/lib').glob('libwebpdecoder.so*'):
            if f.is_symlink():
                (target/'dynamic/lib'/f.name).symlink_to(os.readlink(f))
            else:
                shutil.copy(f,target/'dynamic/lib')
    if grade=='S1':
        (target/'dynamic').rename(base/'unused')
    if grade=='S1' and scope=='screen':
        shutil.copy(e/arch/'F0-static',target/'upstream/client')
        shutil.copy(e/arch/'F0-symbols.json',base)
    (target/'out').mkdir()
    (target/'external').mkdir()
    for who in ['direct','webp']:
        shutil.copy((e/arch if grade!='S1' else e/arch/'A')/who,target/'external')
    for stage in ['A','B']:
        dest=base/'providers'/stage
        dest.mkdir(parents=True)
        if grade=='S1':
            for who in ['direct','webp']:
                shutil.copy(e/arch/stage/who,dest)
        else:
            shutil.copy(e/arch/stage/'libsharpyuv.so.0.1.2',dest/'sharp')
    (target/'inputs').mkdir()
    for name in {r['case']['input'] for r in jobs}:
        shutil.copy(e/'inputs'/name,target/'inputs')
    write(base/'jobs.json',dict(root='/'+key,jobs=jobs))
    shutil.copy(e/arch/'build.json',base)
    shutil.copy(HERE.parent/'d1/observe.py',base/'tools/d1')
    for f in ['batch.py','guest.py','init']:
        shutil.copy(HERE/f,base)
    shutil.copy(e/arch/'enter',base)
    (base/'init').chmod(0o755)
    vm=json.loads((src/'raw/vm.json').read_text())
    args=[a.replace(str(src),str(run)).replace('1536','2048') for a in vm['command']]
    image=run/'boot.cpio'
    with image.open('wb') as out:
        subprocess.run(['bash','-o','pipefail','-c','find . -print0 | cpio -0 -o -H newc --quiet --owner=0:0'],
                       cwd=base,stdout=out,check=True)
    disk=run/'out.tar'
    with disk.open('xb') as f:
        f.truncate((1100 if scope!='screen' else 96)*1024*1024)
    vm.update(command=args,files={p:sha(Path(p)) for p in [args[0],args[args.index('-kernel')+1],str(image)]},
              plan=sha(base/'jobs.json'),started=time.time_ns(),scope=scope)
    write(run/'vm.json',vm)
    shutil.copy(base/'jobs.json',run)
    subprocess.run(args,check=True)
    vm['ended']=time.time_ns()
    write(run/'vm.json',vm)
    subprocess.run(['tar','xf',str(disk)],cwd=run,check=True)

if __name__=='__main__':
    launch(Path(sys.argv[1]),Path(sys.argv[2]),*sys.argv[3:])

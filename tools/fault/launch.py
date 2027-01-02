# SPDX-License-Identifier: BSD-3-Clause
"""Place the fixed M1 installation and test clients in separate offline Linux guests."""
from pathlib import Path
import shutil
import sys
import subprocess
import time
from spec import ARCH, ROOTS, read, write, digest, need

W = Path('/workspace')
HERE = Path(__file__).resolve().parent


def launch(e, work, arch, grade, pilot=False):
    d = e/arch
    folder = work/(arch+'-'+grade)
    folder.mkdir(parents=True)
    b = read(d/'build.json')
    parent = W/'m2'/ARCH[arch]
    base = folder/'initrd'
    shutil.copytree(parent/'initrd',base,symlinks=True)
    root = base/ROOTS[grade][1:]
    if root!=base/'target':
        (base/'target').rename(root)
    cwd = root/b['cwd'][1:]
    if grade=='D1':
        original = W/('m2/verified/x86' if arch=='x86_64' else 'arch/verified/arm-static')/'d1/dynamic'
        (cwd/'dynamic').rename(base/'minimal')
        shutil.copytree(original,cwd/'dynamic',symlinks=True)
    if grade=='S1':
        (cwd/'dynamic').rename(base/'unused')
        (cwd/'upstream/client').rename(base/'unused-client')
    (cwd/'out').mkdir()
    (cwd/'inputs').mkdir()
    shutil.copyfile(e/'trio.rgba',cwd/'inputs/trio.rgba')
    (cwd/'external').mkdir()
    def install(src,dest):
        shutil.copyfile(src,dest)
        dest.chmod(0o755)
    for who in ('direct','webp'):
        install((d/'A' if grade=='S1' else d)/who,cwd/'external'/who)
    if grade=='S1':
        install(d/'A/client',cwd/'upstream/client')
    for p in ('A','B'):
        store = base/'providers'/p
        store.mkdir(parents=True)
        for who in (('direct','webp','client') if grade=='S1' else ('sharp',)):
            install(d/p/Path(b[p][who]['path']).name,store/who)
    (base/'suite').mkdir()
    module = HERE if pilot else e/'tools/fault'
    for f in ('spec.py','inject.py','guest.py'):
        shutil.copyfile(module/f,base/'suite'/f)
    install(d/'enter',base/'enter')
    shutil.copyfile(module.parent/'d1/observe.py',base/'tools/d1/observe.py')

    shutil.copyfile(module/'init',base/'init')
    (base/'init').chmod(0o755)
    shutil.copyfile(d/'build.json',base/'build.json')
    jobs = read(d/(grade+'.json'))
    if pilot:
        jobs = [j for j in jobs if j['stage']!='rollback' and j['phase']!='F0']
    write(folder/'plan.json',dict(arch=arch,grade=grade,root=ROOTS[grade],jobs=jobs,pilot=pilot))
    shutil.copyfile(folder/'plan.json',base/'jobs.json')
    vm = read(parent/'raw/vm.json')
    args = [s.replace(str(parent),str(folder)).replace('quiet panic=-1','quiet panic=-1 FaultVM=1')
            for s in vm['command']]
    image = folder/'boot.cpio'
    with image.open('xb') as stream:
        subprocess.run(['bash','-o','pipefail','-c','find . -print0 | cpio -0 -o -H newc --quiet --owner=0:0'],
                       cwd=base,stdout=stream,check=True)
    with (folder/'out.tar').open('xb') as f:
        f.truncate(128*1024**2)
    paths = [args[0],args[args.index('-kernel')+1],str(image),shutil.which('cpio')]
    meta = dict(command=args,version=vm['qemu'],files={p:digest(p) for p in paths},
                plan=digest(folder/'plan.json'),init=digest(base/'init'),start_ns=time.time_ns())
    if not pilot:
        lock = read(e/'freeze.json')
        for p in paths:
            if p!=str(image):
                need(lock['binaries'][p]==meta['files'][p],'unapproved VM tool')
        for f in [base/'init',*(base/'suite').glob('*.py')]:
            need(digest(f)==lock['files']['tools/fault/'+f.name][1],'unapproved guest code')
    with (folder/'console.log').open('xb') as log:
        status = subprocess.run(args,stdout=log,stderr=log).returncode
    write(folder/'vm.json',dict(meta,status=status,end_ns=time.time_ns()))
    subprocess.run(['tar','xf',folder/'out.tar'],cwd=folder,check=True)
    need(status==0 and 'Fault exit=0' in (folder/'console.log').read_text(),'guest failed')


if __name__=='__main__':
    launch(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), sys.argv[3],sys.argv[4], '--pilot' in sys.argv)

# SPDX-License-Identifier: BSD-3-Clause
"""Build supplemental consumers once. Parent binaries and input bytes come from sealed runs."""
from pathlib import Path
import hashlib
import os
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE=Path(__file__).resolve().parent
W=Path('/workspace')
sys.path[:0]=[str(HERE.parent/k) for k in ('fault','matrix','d1','static')]+[str(HERE)]
from spec import ARCH,ROOTS,WEB,SHARP,digest,read,write,need
import build
import jobs
import launch


def copy(f,dst):
    dst.parent.mkdir(exist_ok=True,parents=True)
    shutil.copyfile(f,dst)


def inventory(folder):
    return {str(f.relative_to(folder)):[f.stat().st_size,digest(f)]
            for f in sorted(folder.rglob('*')) if f.is_file()}


def prepare(e):
    e.mkdir()
    parent=W/'fault-final/e'
    need(digest(parent/'manifest.json')==read(parent/'seal.json')['sha256'],'parent seal')
    frozen=read(parent/'manifest.json')
    def take(path):
        f=parent/path
        need(frozen[path]==[f.stat().st_size,digest(f)],path)
        copy(f,e/path)
    for name in ['trio.rgba','inputs.json','decoder.so']:
        take(name)
    build.WEB_API=['WebPEncode','WebPPictureImportRGBA']
    build.CONSUMERS=['webp']
    build.HERE=HERE
    for a,base in ARCH.items():
        d=e/a
        upstream=W/('m2/verified/x86' if a=='x86_64' else 'arch/verified/arm-static')
        compiler='/usr/bin/cc' if a=='x86_64' else '/workspace/arch/armcc'
        build.build(d,upstream,compiler,HERE.parents[1]/'target/reference/libwebp-1.6.0')
        b=read(d/'build.json')
        old=read(parent/a/'build.json')
        need(digest(parent/a/'build.json')==frozen[a+'/build.json'][1],'build source')
        for k in ['cwd','parent','d1','webp_archive','headers','cpu_header','compiler']:
            need(b[k]==old[k],'changed '+k)
        for k in ['client','enter','direct','A/client','B/client','A/direct','B/direct','A/link.map','B/link.map']:
            take(a+'/'+k)
        b['malloc']=old['malloc']
        for p in ['shared','A','B']:
            for key in ('direct','client'):
                b[p][key]=old[p][key]
            if p!='shared':
                need(b[p]['archive']==old[p]['archive'] and b[p]['sharp']['sha256']==old[p]['sharp']['sha256'],
                     'wrong provider')
        b['arch']=a
        build.put(d/'build.json',b)
        for g in ROOTS:
            write(d/(g+'.json'),jobs.schedule(b,g))


def freeze(e):
    for a in ARCH:
        for name in ("runtime.json","d1.json"):
            f=Path("parents")/a/name
            copy(W/"fault-final/e"/f,e/f)
    binaries={shutil.which(k) for k in ('cpio','tar','bash','find','nm','readelf')}
    guest={}
    for a,name in ARCH.items():
        b=read(e/a/'build.json')
        compiler=read(e/a/'webp-compile.json')['argv'][0]
        need(b['compiler']==digest(compiler),'compiler')
        binaries.add(compiler)
        root=W/'m2'/name
        meta=read(root/'raw/vm.json')
        args=meta['command']
        for flag in ['-bios','-kernel']:
            if flag in args:
                binaries.add(args[args.index(flag)+1])
        binaries.add(args[0])
        need(args[args.index('-nic')+1]=='none' and args[args.index('-accel')+1]=='tcg','TCG confinement')
        guest[a]=dict(gdb=digest(root/'initrd/usr/bin/gdb'),python=digest(root/'initrd/usr/bin/python3'),
                      version=meta['qemu'],command=[arg.replace(str(root),'{run}').replace(
                      'quiet panic=-1','quiet panic=-1 FaultVM=1') for arg in args])
        need(digest(root/'initrd/tools/d1/calibration.py')==digest(HERE.parent/'d1/calibration.py'),
             'calibration')
    binaries.update(['/workspace/arch/host/usr/bin/aarch64-linux-gnu-gcc-14',sys.executable])
    for part,files in [('fault','spec.py guest.py init launch.py common.h provenance.py check.py'),
                       ('d1','observe.py capture.py calibration.py review.py upstream.py'),
                       ('matrix','build.py events.py identity.py screen.py planes.py roster.py'),
                       ('static','s_link.py')]:
        for f in files.split():
            copy(HERE.parent/part/f,e/'tools'/part/f)
    for f in ('webp.c','collect.py','jobs.py','series.py','sequence.py'):
        copy(HERE/f,e/'tools/acceptance'/f)
    copy(HERE/'series.py',e/'tools/fault/inject.py')
    import time
    write(e/'freeze.json',dict(version='v0.7-series-1',guest=guest,python=sys.version,time_ns=time.time_ns(),
        files=inventory(e),binaries={p:digest(p) for p in sorted(binaries)}))
    print('frozen',digest(e/'freeze.json'))


def collect(e,out,a,g):
    lock=read(e/'freeze.json')
    for k,v in lock['files'].items():
        need(digest(e/k)==v[1],'changed '+k)
    label=a+'-'+g
    dst=out/label
    dst.mkdir(parents=True)
    with TemporaryDirectory(dir=out,prefix='vm-') as temp:
        vm=Path(temp)/label
        try:
            launch.launch(e,Path(temp),a,g)
        finally:
            for name in ('vm.json','console.log','plan.json'):
                if (vm/name).is_file():
                    copy(vm/name,dst/name)
            if (vm/'results').exists():
                shutil.copytree(vm/'results',dst/'results')
    print(label,'collected')


if __name__=='__main__':
    cmd=sys.argv[1]
    e=Path(sys.argv[2]).resolve()
    if cmd=='prepare':
        prepare(e)
    elif cmd=='freeze':
        freeze(e)
    elif cmd=='collect':
        collect(e,Path(sys.argv[3]).resolve(),*sys.argv[4:])
    else:
        raise ValueError(cmd)

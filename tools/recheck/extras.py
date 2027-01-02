#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Collect against immutable upstream inputs and the two approved §5 releases."""
from setup import *
sys.path[:0]=[str(TOOLS/k) for k in ('d2','acceptance')]
import common
import enrich


def tree(src,dst):
    shutil.copytree(src,dst,symlinks=True,copy_function=shutil.copy)


def prepare(w,plan):
    e=w/'extra'
    e.mkdir()
    copy(plan,e/'plan.txt')
    for name in ('acceptance','d1','d2','matrix','static','fault','cpu','recheck'):
        shutil.copytree(TOOLS/name,e/'tools'/name,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
    _,index=parent('p1')
    for a in ARCH:
        src=W/('m2/verified/x86' if a=='x86_64' else 'arch/verified/arm-static')/'d1'
        d=e/'roots'/a
        d.mkdir(parents=True)
        common.plan_for(src, 'cortex-a72' if a=='aarch64' else 'Haswell-noTSX')
        for name in ('upstream','dynamic','static','runs','frozen'):
            tree(src/name,d/name)
        for name in ('manifest.json','report.json','seal.json'):
            copy(src/name,d/name)
        sdk=P/a/'P1/candidate'
        for f in sdk.rglob('*'):
            if f.is_file() and not f.is_symlink():
                check(f,P,index)
        tree(sdk,d/'candidate')
        copy(P/'manifest.json',d/'p1-manifest.json')
        copy(w/'matrix'/a/'parent-d1-frozen-selection.json',d/'p1-selection.json')
        lib=d/'candidate/sdk/lib'/LIB
        (d/'p1.nm').write_text(common.capture.symbols(lib)[1])
        if a=='x86_64':
            cpu=W/'arch/cpu/raw'
            tree(cpu/'pictures',d/'pictures')
            copy(cpu/'isa',d/'isa')
            (d/'isa').chmod(0o755)
            need(digest(cpu/'avx2.c')==digest(TOOLS/'cpu/avx2.c')
                 and digest(d/'isa')==read(cpu/'plan.json')['isa'],'ISA witness')
            need(inventory(d/'pictures')==read(cpu/'plan.json')['extra'],'cold input')
        for model,arch in common.MODELS.items():
            if arch==a:
                for grade in ('D1','D2'):
                    put(d/(grade+'-'+model+'.json'),common.plan_for(d,model,grade))
    v=w/'series'
    old=P/'smoke'
    lock=read(old/'freeze.json')
    for k in lock['files']:
        check(old/k,P,index)
        copy(old/k,v/k)
    check(old/'freeze.json',P,index)
    copy(old/'freeze.json',v/'parent-lock.json')
    for path,h in lock['binaries'].items():
        need(digest(path)==h,'series tool '+path)
    for name in ('cpu_extra.py','cpu_guest.py'):
        copy(TOOLS/'acceptance'/name,v/'tools/acceptance'/name)
    put(v/'freeze.json',dict(lock,version='M3-P1-106',time_ns=time.time_ns(),files=inventory(v)))
    capture=[shutil.which(n) for n in ['cc','git','cmake','make','pkg-config','readelf','ld','as','qemu-aarch64',
                                     'nm','cpio','qemu-system-x86_64','qemu-system-aarch64']]
    capture+=['/workspace/arch/armcc','/workspace/arch/host/usr/bin/aarch64-linux-gnu-gcc-14']
    rules=dict(version='v0.7-M3-P1-Linux-1',time_ns=time.time_ns(),python=sys.version,
               acquire={p:digest(p) for p in capture},files=inventory(e),series=digest(v/'freeze.json'),
               parents=PINS,groups=[a+'-'+g for a in ARCH for g in ['D1','D2','S1']],
               checks=['upstream','consumer','ABI/runtime','attribution','execution','results/errors','trust'],
               order='sorted JSON; no exclusions',scope='P0 only; no F3 or measured production scan claim')
    put(e/'rules.json',rules)
    print('extra',digest(e/'rules.json'),flush=True)


if __name__=='__main__':
    w=Path(sys.argv[1]).resolve()
    if sys.argv[2]=='prepare':
        prepare(w,Path(sys.argv[3]))
    elif sys.argv[2]=='dev':
        enrich.get(w/'extra',w/'extra/roots')

# SPDX-License-Identifier: BSD-3-Clause
"""Freeze approvals before use. Materialize the supplemental RGBA originals once, before sealing."""
from pathlib import Path
import ctypes
import os
import shutil
import sys
import time

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from rebuild import PARENTS,read,write,need,digest
from sequence import decode,ARCH,ROOTS
from collect import inventory,copy

W=Path('/workspace')


def freeze(e,plan):
    copy(plan,e/'plan.txt')
    copy(W/'m2/verified/x86/d1/frozen/compare.py',e/'legacy/compare.py')
    for f in HERE.iterdir():
        if not f.is_file() or f.suffix not in ('.sh','.py','.c','.txt'):
            continue
        target=e/'tools/acceptance'/f.name
        if target.exists():
            need(digest(target)==digest(f),'previously frozen tool '+f.name)
        else:
            copy(f,target)
    parents={}
    for name,_ in PARENTS.values():
        f=W/(name+'.tar')
        h=digest(f)
        need(h==Path(str(f)+'.sha256').read_text().split()[0],'parent identity')
        parents[f.name]=[f.stat().st_size,h]
    capture=[shutil.which(n) for n in ['cc','git','cmake','make','pkg-config','readelf','ld','as','qemu-aarch64']]
    capture+=['/workspace/arch/armcc','/workspace/arch/host/usr/bin/aarch64-linux-gnu-gcc-14']
    replay=['/usr/bin/python3','/usr/bin/tar','/usr/bin/zstd','/lib/x86_64-linux-gnu/libc.so.6',
            '/lib64/ld-linux-x86-64.so.2','/lib/x86_64-linux-gnu/libm.so.6']
    files={'tools/'+k:v for k,v in inventory(e/'tools').items()}
    for name in ['plan.txt','cpu/lock.json','freeze.json','legacy/compare.py']:
        files[name]=[(e/name).stat().st_size,digest(e/name)]
    rules=dict(version='M2-v0.7-linux-1',time_ns=time.time_ns(),parents=parents,files=files,
               python=sys.version,replay={p:digest(p) for p in replay},acquire={p:digest(p) for p in capture},
               groups=[a+'-'+g for a in ARCH for g in ROOTS],stages=['A','B','rollback (D only)'],
               checks=['upstream','consumer','ABI/runtime','attribution','execution','results/errors','trust'],
               ordering='UTF-8, sorted keys. No excluded fields in canonical results or request reports.',
               rule='All applicable checks are required. No verdict on missing evidence. Replay initially pending.',
               decoder='sealed x86_64 libwebp WebPDecodeRGBA, 5x5, straight RGBA, 20 bytes/row',
               extra=dict(series=106,valid_fresh=[1,3,4,5,105,106],reuse=[5,104],overlap=[105,106],
                          static_cpu=38,substitutions=['libsharpyuv.a','libsharpyuv.so.0.1.2']))
    write(e/'rules.json',rules)
    print('rules',digest(e/'rules.json'))


def close(e):
    rules=read(e/'rules.json')
    for k,h in {**rules['replay'],**rules['acquire']}.items():
        need(h==digest(k),'tool '+k)
    for lock in (rules,read(e/'freeze.json')):
        for k,item in lock['files'].items():
            need([(e/k).stat().st_size,digest(e/k)]==item,'frozen identity '+k)
    decoder=ctypes.CDLL(str(e/'decoder.so'))
    index={}
    for label in rules['groups']:
        vm=e/'raw'/label
        for j in read(vm/'plan.json')['jobs']:
            folder=vm/'results'/j['id']
            key=label+'/'+j['id']
            rec=index[key]=dict(trace=digest(folder/'trace.json'),request=j['id'],phase=j['phase'],
                                root=str(folder.relative_to(e)),outputs={})
            if j['who']=='webp':
                d=folder/'decoded'
                d.mkdir()
                for f in sorted((folder/'files').glob('*.bin')):
                    decoded=decode(f.read_bytes(),5,5,decoder)
                    with (d/f.stem).open('xb') as stream:
                        stream.write(decoded)
                    rec['outputs'][f.stem]=[digest(f),digest(d/f.stem)]
    need(len(index)==108 and sum(len(i['outputs']) for i in index.values())==3834,'series inventory')
    write(e/'index.json',index)
    manifest=inventory(e)
    write(e/'manifest.json',manifest)
    write(e/'seal.json',dict(files=len(manifest),manifest=digest(e/'manifest.json'),rules=digest(e/'rules.json'),
                             time_ns=time.time_ns()))
    for f in e.rglob('*'):
        if f.is_file():
            f.chmod(f.stat().st_mode & ~0o222)
    print('seal',read(e/'seal.json'))


if __name__=='__main__':
    e=Path(sys.argv[2]).resolve()
    if sys.argv[1]=='freeze':
        freeze(e,Path(sys.argv[3]).resolve())
    elif sys.argv[1]=='close':
        close(e)
    else:
        raise SystemExit('freeze or close')

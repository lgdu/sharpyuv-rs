#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Lock the review inputs, archive all raw decoding results, then close the record."""
import ctypes
import os
from pathlib import Path
import shutil
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from measure import WORK, PARENTS, digest, files, need, read, save

RULE = 'v0.7-M3-ARGB-1'
M2 = '35af40537329260435d60d1da4d47497ad87cd84b3c4905ca8d2d6c212dd7c02'
DECODER = '0c1330d82d284ec6a4fb7109ebd332b892fea462f66af994241cd25bffa1ff8d'
GROUPS = [a+'-'+g for a in ('aarch64','x86_64') for g in ('D1','D2','S1')]


def parents(e):
    old = WORK/'acceptance/run'
    faults = WORK/'fault-final/e'
    aux = e/'inputs'

    def copy(src,name):
        target = aux/name
        target.parent.mkdir(exist_ok=True,parents=True)
        shutil.copyfile(src,target)

    copy(old/'manifest.json','m2.json')
    copy(faults/'manifest.json','fault.json')
    copy(faults/'tools/fault/direct.c','direct.c')
    copy(WORK/'grid/e/tools/c_client.c','c_client.c')
    for arch,root in PARENTS.items():
        copy(root/'frozen/client.c',arch+'/client.c')
        for key in ['compile','shared']:
            file = 'webp-'+key+'.json'
            copy(old/arch/file,arch+'/'+file)
            file = 'direct-'+key+'.json'
            copy(faults/arch/file,arch+'/'+file)
        for f in (root/'dynamic/include').rglob('*'):
            if f.is_file():
                copy(f,arch+'/include/'+str(f.relative_to(root/'dynamic/include')))
    copy(WORK/'m3/measure.log','excluded-pilot.log')
    copy(WORK/'m3/raw/tools/probe.c','excluded-pilot.c')
    copy(WORK/'m3/grid-qemu-debug/aarch64/results/A/dynamic/assertions/full.json','excluded-qemu.json')
    copy(WORK/'m3/grid-qemu-debug/qemu-usage.zlib','excluded-qemu.zlib')


def freeze(e,plan):
    parents(e)
    review = e/'review'
    review.mkdir(exist_ok=True)
    for f in HERE.iterdir():
        if f.suffix in ('.py','.sh'):
            shutil.copyfile(f,review/f.name)
    shutil.copyfile(plan,e/'plan.txt')
    locked = {k:files(e/k) for k in ['review','tools','smoke/tools','grid/tools','inputs']}
    for k in ('base.json','baseline.json','candidate.json','plan.txt','height/freeze.json',
              'height/reference.json','bands/freeze.json','smoke/freeze.json','cli/freeze.json','grid/freeze.json'):
        locked[k] = digest(e/k)
    tools = [sys.executable,'/usr/bin/tar','/usr/bin/zstd','/lib/x86_64-linux-gnu/libc.so.6',
             '/lib64/ld-linux-x86-64.so.2','/lib/x86_64-linux-gnu/libm.so.6']
    need(digest(e/'smoke/decoder.so')==DECODER and digest(e/'report.json')==M2,'parent files')
    save(e/'rules.json',dict(version=RULE,time_ns=time.time_ns(),locked=locked,
         decoder=DECODER,python=sys.version,tools={f:digest(f) for f in tools},groups=GROUPS,
         coverage=dict(memory=216,grid=16,series=3834,cli=45,diagnostics=12,bands=28),
         scope='Section 5 diagnostics and partial P0 only. No M3 compatibility, F3 or release decision.',
         order='Sorted UTF-8 JSON keys, no field dropped. No rounding of integer byte counts.',
         grid='1152 ordered outer calls per run, including matrix bytes, padding and both assertion modes.',
         ledger='Live library heap by pointer, caller and named table payload separately. Native VmHWM in KiB.',
         decode='WebPDecodeRGBAInto, straight RGBA, width 5, height 5, stride 20.'))


def series_index(e, lock=False):
    v = e/'smoke'
    if lock:
        sys.path.insert(0,str(v/'tools/acceptance'))
        import sequence
        decoder = ctypes.CDLL(str(v/'decoder.so'))
    index = {}
    for label in GROUPS:
        vm = v/'raw'/label
        for j in read(vm/'plan.json')['jobs']:
            f = vm/'results'/j['id']
            key = label+'/'+j['id']
            row = dict(trace=digest(f/'trace.json'),phase=j['phase'],stage=j['stage'],outputs={})
            need(key not in index,'duplicate series')
            index[key]=row
            if j['who']!='webp':
                continue
            d = f/'decoded'
            if lock:
                d.mkdir()
            for output in sorted((f/'files').glob('*.bin')):
                decoded = d/output.stem
                if lock:
                    with decoded.open('xb') as stream:
                        stream.write(sequence.decode(output.read_bytes(),5,5,decoder))
                row['outputs'][output.stem]=[digest(output),digest(decoded)]
            need(set(row['outputs'])=={x.name for x in d.iterdir()},'decoded inventory')
    need(len(index)==188 and sum(len(x['outputs']) for x in index.values())==3834,'series inventory')
    return index


def close(e):
    rules = read(e/'rules.json')
    for k,v in rules['locked'].items():
        need((files(e/k) if isinstance(v,dict) else digest(e/k))==v,'review changed '+k)
    need(digest(e/'smoke/decoder.so')==DECODER,'decoder')
    save(e/'index.json',series_index(e,True))
    manifest = files(e)
    save(e/'manifest.json',manifest)
    save(e/'seal.json',dict(version=RULE,time_ns=time.time_ns(),files=len(manifest),
         bytes=sum(item[0] for item in manifest.values()),manifest=digest(e/'manifest.json'),
         rules=digest(e/'rules.json'),links={str(f.relative_to(e)):os.readlink(f)
         for f in e.rglob('*') if f.is_symlink()}))
    for f in e.rglob('*'):
        if f.is_file() and not f.is_symlink():
            f.chmod(f.stat().st_mode & ~0o222)
    print('sealed',digest(e/'manifest.json'),len(manifest))


if __name__=='__main__':
    root = Path(sys.argv[2]).resolve()
    if sys.argv[1]=='freeze':
        freeze(root,sys.argv[3])
    elif sys.argv[1]=='close':
        close(root)
    else:
        raise SystemExit('freeze or close')

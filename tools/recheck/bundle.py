#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Freeze the join rules separately from the per-suite approvals, then seal raw inputs."""
from pathlib import Path
import os
import sys
import time
import shutil
import json
sys.path.insert(0,str(Path(__file__).resolve().parent))
from setup import ARCH,SDK,TOOLS,PINS,W,P,need,digest,read,put,copy,inventory,check

PARTS=('matrix','grid','fault','series','ivy','static','extra','support')
LOCKS=['matrix/freeze.json','matrix/screen-lock.json','matrix/reader.json','grid/freeze.json',
       'fault/freeze.json','extra/rules.json','series/freeze.json','ivy/freeze.json','static/lock.json']
VERSION='v0.7-M3-P1-linux-p0.4'
DEPS=['/usr/bin/python3','/usr/bin/zstd','/usr/bin/tar','/lib/x86_64-linux-gnu/libc.so.6',
      '/lib/x86_64-linux-gnu/libm.so.6','/lib64/ld-linux-x86-64.so.2']


def snapshot(e):
    index={}
    for f in sorted(e.rglob('*')):
        k=str(f.relative_to(e))
        if k in ('manifest.json','seal.json'):
            continue
        if f.is_symlink():
            need(f.resolve().is_relative_to(e) and f.exists(),'bad link '+k)
            index[k]=['link',os.readlink(f)]
        elif f.is_file():
            index[k]=[f.stat().st_size,digest(f)]
        else:
            need(f.is_dir(),'unexpected file '+k)
    return index


def lock(w):
    e=w/'release/evidence'
    e.mkdir(parents=True)
    for part in ('recheck','acceptance','matrix','d1','d2','fault','static','grid','cpu'):
        shutil.copytree(TOOLS/part,e/'tools'/part,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
    copy(W/'m2/verified/x86/d1/frozen/compare.py',w/'series/legacy/compare.py')
    for k in ('regression/log','regression/check.sh','regression/run.sh','candidate.json','commit','source.tar'):
        copy(P/k,w/'support'/k)
    for a in ARCH:
        for f in (P/'inputs'/a).rglob('*'):
            if f.is_file():
                copy(f,w/'support'/f.relative_to(P))
    for k in ('inputs/direct.c','inputs/c_client.c','inputs/fault.json','inputs/m2.json'):
        copy(P/k,w/'support'/k)
    for k,entry in inventory(w/'support').items():
        need(entry==read(P/'manifest.json')[k],'parent '+k)
    groups=[a+'-'+g for a in ARCH for g in ('D1','D2','S1')]
    rules=dict(version=VERSION,time_ns=time.time_ns(),groups=groups,approvals={k:digest(w/k) for k in LOCKS},
        python=sys.version,dependencies={k:digest(k) for k in DEPS},files=snapshot(e),sdk=SDK,parents=PINS,
        plan=digest(w/'extra/plan.txt'),support=inventory(w/'support'),legacy=digest(w/'series/legacy/compare.py'),
        applies={k:dict(deployment=k[-2:]!='S1',cwebp=k[-2:]!='S1',static=k[-2:]=='S1',
                         restricted=k.startswith('x86'),grid=9216,webp=856 if k.endswith('S1') else 1216,
                         fault=108,rollback=k[-2:]!='S1',layers=['F0','F1','F2','FI']) for k in groups},
        canonical='sorted UTF-8 JSON; identical bytes including per-request results; no excluded fields',
        decision='§4.5 all seven per group, trust pending until two independent calculations agree',
        scope='M3 P1; P0 only. No F3. No formal scan observation claim.')
    if (w/'excluded').exists():
        rules['excluded']=inventory(w/'excluded')
    put(e/'rules.json',rules)
    print('join lock',digest(e/'rules.json'),flush=True)


def matches(expected,actual,prefix):
    for k,v in expected.items():
        need(actual.get(k)==v,prefix+k)


def approved(e):
    rules=read(e/'rules.json')
    need(rules['version']==VERSION and rules['sdk']==SDK and rules['parents']==PINS and
         rules['python']==sys.version and rules['dependencies']=={k:digest(k) for k in DEPS},
         'Python or runtime identity')
    need(rules['plan']==digest(e/'extra/plan.txt') and rules['support']==inventory(e/'support')
         and rules['legacy']==digest(e/'series/legacy/compare.py'),'support inputs')
    for k,h in rules['approvals'].items():
        need(digest(e/k)==h,'approval '+k)
        if k.endswith('lock.json') or k=='matrix/reader.json':
            continue
        root=e/Path(k).parent
        for name,item in read(e/k)['files'].items():
            f=root/name
            need([f.stat().st_size,digest(f)]==item,'tool or input '+name)
    need(inventory(e/'excluded')==rules.get('excluded',{}),'excluded material')
    for a in ARCH:
        index=read(e/'extra/roots'/a/'p1-manifest.json')
        for k,v in rules['support'].items():
            need(index[k]==v,'parent recording '+k)
    for key,item in rules['files'].items():
        file=e/key
        need(item==[file.stat().st_size,digest(file)],'replay module '+key)
    return rules


def assemble(w):
    e=w/'release/evidence'
    def bring(src,dest):
        shutil.copytree(src,dest,symlinks=True,copy_function=os.link)
    for key in PARTS:
        bring(w/key,e/key)
    for grade in ('D1','D2'):
        for model in ('Haswell-noTSX','IvyBridge','cortex-a72'):
            key=grade+'-'+model
            raw=w/'deploy-vm'/key/'raw'
            need('D2 exit=0' in (raw/'console.log').read_text(),'unfinished '+key)
            bring(raw,e/'extra/deploy'/key)
    if (w/'excluded').exists():
        bring(w/'excluded',e/'excluded')
    seal(e)


def seal(e):
    rules=approved(e)
    for task in ('matrix','grid','fault'):
        need(digest(e/task/'manifest.json')==read(e/task/'seal.json')['sha256'],'unsealed '+task)
    for f in e.rglob('*'):
        if not f.is_symlink() and f.is_file() and f.stat().st_mode&0o222:
            f.chmod(f.stat().st_mode&~0o222)
    index=snapshot(e)
    put(e/'manifest.json',index)
    put(e/'seal.json',dict(id=VERSION,sha256=digest(e/'manifest.json'),files=len(index),
        rules=digest(e/'rules.json'),approvals=rules['approvals'],sealed_ns=time.time_ns()))
    for k in ('manifest.json','seal.json'):
        (e/k).chmod(0o444)
    print('sealed',len(index),digest(e/'manifest.json'),flush=True)


def validate(e):
    seal=read(e/'seal.json')
    need(seal['sha256']==digest(e/'manifest.json') and seal['rules']==digest(e/'rules.json'),'receipt')
    index=read(e/'manifest.json')
    actual=snapshot(e)
    matches(index,actual,'changed ')
    need(index==actual and len(index)==seal['files'] and all(not (p.stat().st_mode&0o222)
         for p in e.rglob('*') if not p.is_symlink() and p.is_file()),'unlisted or writable evidence')
    rules=approved(e)
    need(seal['approvals']==rules['approvals'] and seal['sealed_ns']>rules['time_ns'],'approval chain')
    print('verified',seal['sha256'],flush=True)


if __name__=='__main__':
    {'lock':lock,'assemble':assemble,'validate':validate,'seal':seal}[sys.argv[1]](Path(sys.argv[2]).resolve())

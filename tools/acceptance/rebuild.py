# SPDX-License-Identifier: BSD-3-Clause
"""Unpack each digest-pinned parent in a private temporary directory. Only run offline readers."""
from pathlib import Path
import hashlib
import json
import os
import subprocess
import sys
import tempfile

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/'fault'))
from spec import read,write,digest,need

PARENTS={
    'm1':('m1-linux-architectures','architecture-delivery'),
    'd2':('m2-d2-linux','m2-d2-delivery'),
    'matrix':('m2-matrix-linux','m2-matrix-linux'),
    'grid':('m2-c-grid-linux','m2-c-grid-linux'),
    'fault':('m2-fault-linux','m2-fault-linux')
}
PY='/usr/bin/python3'
ENV={'LC_ALL':'C','PATH':'/nonexistent'}


def unpack(tar,d):
    d.mkdir()
    subprocess.run(['/usr/bin/tar','--no-same-owner','-xf',str(tar),'-C',str(d)],check=True,
                   env={'LC_ALL':'C','PATH':'/usr/bin:/bin'})


def clean(path,script,*args):
    path.mkdir()
    subprocess.run([PY,'-IBS',script,*args],env=ENV,cwd=path,check=True)


def same(new,*items):
    for item in items:
        need(digest(new)==digest(item),'parent replay divergence '+item.name)


def inputs(folder):
    lock=read(folder/'manifest.json')
    for key,(size,sha) in lock.items():
        f=folder/key
        need(not f.is_symlink() and f.stat().st_size==size and not f.stat().st_mode&0o222 and digest(f)==sha,
             'changed input '+key)
    need({str(f.relative_to(folder)) for f in folder.rglob('*') if f.is_file()}==
         set(lock)|{'manifest.json','seal.json'},'supplement file set')
    need(not any(f.is_symlink() for f in folder.rglob('*')),'supplement symlink')
    seal=read(folder/'seal.json')
    need(all(not (folder/k).stat().st_mode&0o222 for k in ('manifest.json','seal.json'))
         and seal['manifest']==digest(folder/'manifest.json') and seal['files']==len(lock)
         and seal['rules']==digest(folder/'rules.json'),'supplement identity')
    rules=read(folder/'rules.json')
    for item in ('freeze.json','rules.json'):
        for k,v in read(folder/item)['files'].items():
            need(lock.get(k)==v,'unapproved file '+k)
    for p,h in rules['replay'].items():
        need(digest(p)==h,'replay executable '+p)
    need(sys.version==rules['python'],'replay Python')
    return rules


def batch(e,pool,out):
    need(not list(out.iterdir()) and not out.is_relative_to(e) and
         sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode and __debug__,'empty isolated task')
    expected=inputs(e)
    pinned=expected['parents']
    for name,spec in pinned.items():
        f=pool/name
        need([f.stat().st_size,digest(f)]==spec,'parent archive '+name)
    work=out/'fresh'
    work.mkdir()
    ledger={}
    for name,(tarname,folder) in PARENTS.items():
        with tempfile.TemporaryDirectory(dir=out) as tmp:
            tmp=Path(tmp)
            unpack(pool/(tarname+'.tar'),tmp/'package')
            d=tmp/'package'/folder
            if name=='m1':
                paths=[]
                for arch,pkg in [('x86_64','x86-parent'),('aarch64','arm64-static-evidence')]:
                    s=tmp/arch
                    unpack(d/(pkg+'.tar.gz'),s)
                    paths.append(s)
                    same(e/'parents'/arch/'d1.json',s/'d1/manifest.json')
                    if arch=='x86_64':
                        same(e/'decoder.so',s/'d1/dynamic/lib/libwebpdecoder.so.3.2.0')
                        same(e/'legacy/compare.py',s/'d1/frozen/compare.py')
                    same(d/('sdk-linux-'+arch+'.tar.gz'),s/'d1/candidate/sdk.tar.gz')
                    dest=work/(arch+'-d1')
                    clean(dest,HERE/'worker.py','d1',s/'d1')
                    same(dest/'report.json',s/'d1/report.json',s/'d1/replay.json')
                    dest=work/(arch+'-s1')
                    clean(dest,d/'isolated_replay.py',s)
                    same(dest/'recomputed.json',s/'report.json',s/'replay.json')
                    if arch=='aarch64':
                        same(dest/'recomputed.json',d/'arm64-static-report.json',d/'arm64-static-replay.json')
                        same(work/(arch+'-d1/report.json'),d/'arm64-d1-report.json',d/'arm64-d1-replay.json')
                unpack(d/'x86-cpu-evidence.tar.gz',tmp/'cpu')
                clean(work/'cpu',HERE/'worker.py','cpu',tmp/'cpu',paths[0])
                same(work/'cpu/report.json',d/'x86-cpu-report.json',d/'x86-cpu-replay.json')
                ledger['isa']=digest(tmp/'cpu/raw/isa')
                clean(work/'origin',HERE/'worker.py','origin',e,*paths)
                ledger['parents']={a:dict(static=digest(s/'seal.json'),d1=digest(s/'d1/seal.json'))
                                   for a,s in zip(('x86_64','aarch64'),paths)}
            elif name=='d2':
                unpack(d/'m2-d2-evidence.tar.gz',tmp/'d2')
                raw=tmp/'d2/evidence'
                clean(work/'d2',raw/'tools/d2/isolated.py',raw)
                result=work/'d2/recomputed.json'
                same(result,d/'m2-d2-report.json',d/'m2-d2-replay.json')
                for a in ledger['parents']:
                    same(raw/'parents'/a/'report.json',work/(a+'-d1/report.json'))
                receipt=read(d/'replay-receipt.json')
            else:
                unpack(d/'evidence.tar.zst',tmp/'raw')
                raw=tmp/'raw/evidence'
                tool=raw/('reader' if name=='matrix' else 'tools/'+name)/'offline.py'
                clean(work/name,tool,raw)
                result=work/name/'report.json'
                same(result,d/'report.json',d/'replay.json')
                receipt=read(d/'receipt.json')
                for a in ('x86_64','aarch64'):
                    if name=='fault':
                        same(e/'parents'/a/'runtime.json',raw/'parents'/a/'runtime.json')
                        same(e/'decoder.so',raw/'decoder.so')
                    ledger[name+'-'+a]=dict(build=digest(raw/a/'build.json'),static={
                        p:{f.name:digest(f) for f in (raw/a/p).iterdir() if f.name in
                           ('webp','direct','assertions','ndebug')} for p in ['A','B']})
                if name=='matrix':
                    ledger['pixels']={f.name:digest(f) for f in (raw/'inputs').glob('*.rgba')}
                if name=='fault':
                    ledger['trio']=digest(raw/'trio.rgba')
            if name!='m1':
                need(digest(result)==receipt['first']==receipt['replay'] and not receipt['differences']
                     and receipt['manifest']==digest(raw/'manifest.json'),'parent receipt '+name)
                ledger[name]=dict(manifest=receipt['manifest'],report=digest(result),tool=receipt['id'])
            print(name,'fresh replay matched',flush=True)
    write(work/'index.json',ledger)
    clean(out/'verdict',HERE/'worker.py','combine',e,work)
    print('Reconstructed',digest(out/'verdict/report.json'))


if __name__=='__main__':
    batch(*(Path(p).resolve() for p in sys.argv[1:]))

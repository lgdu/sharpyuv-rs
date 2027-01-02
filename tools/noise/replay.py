# SPDX-License-Identifier: BSD-3-Clause
"""Offline only. Run with Python -IBS, a new cwd and no usable PATH."""
from pathlib import Path
import json
import os
import sys

here=Path(__file__).resolve().parent
e=here.parent/'evidence' if here.name=='reviewer' else here.parent
s=e/'scan'
sys.path[:0]=[str(here),str(s/'tools/matrix'),str(s/'scans')]
from prepare import need,read,sha,SCAN,RECEIPT,RESULT


def isolate():
    cwd=Path.cwd()
    need(sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode and __debug__ and
         not list(cwd.iterdir()) and not cwd.is_relative_to(e),'empty isolated process required')
    std=Path(os.__file__).resolve().parent
    runtime={Path(p).resolve() for p in (sys.executable,'/lib/x86_64-linux-gnu/libc.so.6',
                                       '/lib64/ld-linux-x86-64.so.2')}
    def hook(name,args):
        if name.startswith(('os.exec','os.fork','os.spawn','os.posix_spawn','os.system','subprocess.',
                            'socket.','os.rename','os.link','os.symlink','os.chmod','os.remove')):
            raise RuntimeError(name)
        if name=='ctypes.dlopen' and args[0]:
            need(Path(args[0]).resolve()==s/'decoder.so','external decoder')
        if name not in ('open','os.listdir','os.scandir') or isinstance(args[0],int):
            return
        f=Path(args[0] or '.').resolve()
        if name=='open' and args[2] & (os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC):
            need(f.parent==cwd and f.name in ['report.json','f3-lock.json'],'unexpected write')
        else:
            need(f.is_relative_to(e) or f.is_relative_to(here) or f.is_relative_to(std) or f in runtime,'forbidden read '+str(f))
    sys.addaudithook(hook)


def audit():
    seal=read(e/'seal.json')
    manifest=read(e/'manifest.json')
    need(sha(e/'manifest.json')==seal['manifest'] and sha(e/'approval.json')==seal['approval'],'seal')
    if here.name=='reviewer':
        revision=read(here/'approval.json')
        need(revision['source']==seal['manifest'] and revision['previous']==seal['approval'] and
             revision['python']==sys.version and revision['ns']>seal['closed'],'review approval')
        files={}
        for p in here.iterdir():
            need(p.is_file() and not p.is_symlink() and not p.stat().st_mode&0o222,'review file')
            if p.name!='approval.json':
                files[p.name]=[p.stat().st_size,sha(p)]
        original=e/'noise'
        need(files==revision['files'] and set(files)=={p.name for p in original.iterdir()}|{'export.log'},
             'review tools')
        changed={p.name for p in original.iterdir() if files[p.name][1]!=sha(p)}
        need(changed=={'noise_rules.py','replay.py','sign.py','run.sh','pack.sh','verify.sh'},'review scope')
        def rules(base):
            return (base/'noise_rules.py').read_bytes().split(b'def lock(')[0]
        need(rules(here)==rules(original),'changed noise rule')
    actual=set()
    for p in e.rglob('*'):
        need(not p.is_symlink(),'symlink')
        if not p.is_file():
            continue
        need(not p.stat().st_mode&0o222,'writable input')
        if p not in [e/'manifest.json',e/'seal.json']:
            name=str(p.relative_to(e))
            need(manifest.get(name)==[p.stat().st_size,sha(p)],'object mismatch '+name)
            actual.add(name)
    need(actual==set(manifest) and len(actual)==seal['files'],'missing raw evidence')
    approval=read(e/'approval.json')
    need(approval['python']==sys.version and approval['program']==sys.executable and
         approval['pairs']==6 and all(manifest[k]==v for k,v in approval['files'].items()),'approval')
    for f in (sys.executable,'/lib/x86_64-linux-gnu/libc.so.6','/lib64/ld-linux-x86-64.so.2'):
        need(sha(Path(f))==approval['tools'][f],'runtime '+f)
    before,after=[read(e/(k+'.json')) for k in ['before','after']]
    for x in (before,after):
        need(x['tools']==approval['tools'] and x['approval']==seal['approval'] and
             x['python']==sys.version,'actual tool identity')
    need(approval['ns']<before['ns']<after['ns']<seal['closed'] and
         before['quota']==after['quota'] and before['kernel']==after['kernel'],'freeze order')
    need(sha(s/'manifest.json')==SCAN==approval['parent'] and sha(e/'scan-receipt.json')==RECEIPT and
         read(e/'scan-receipt.json')['replay']==RESULT,'predecessor')


if __name__=='__main__':
    isolate()
    audit()
    from report import review
    from noise_rules import lock
    result=review(e)
    if here.name=='reviewer':
        result['review_approval']=sha(here/'approval.json')
    for filename,value in [('report.json',result),('f3-lock.json',lock(e,result))]:
        with Path(filename).open('x') as out:
            json.dump(value,out,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False)
            out.write('\n')

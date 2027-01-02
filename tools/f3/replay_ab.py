# SPDX-License-Identifier: BSD-3-Clause
"""Reconstruct F3 directly from the sealed request, kernel, debugger and clock records."""
from pathlib import Path
import os
import sys

here=Path(__file__).resolve().parent
e=here.parent
origin=e.parent/'origin'
old=origin/'evidence'
s=old/'scan'
sys.path[:0]=[str(here),str(old/'noise'),str(s/'tools/matrix'),str(s/'scans')]
from prepare_ab import read,sha,put,chain,need,ARCHES,GRADES,BLOCKS,LOCK,MANIFEST


def isolate():
    cwd=Path.cwd()
    std=Path(os.__file__).resolve().parent
    need(sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode and __debug__
         and not list(cwd.iterdir()) and not cwd.is_relative_to(e) and not cwd.is_relative_to(origin),'isolation')
    runtime={Path(k).resolve() for k in (sys.executable,'/lib/x86_64-linux-gnu/libc.so.6',
                                        '/lib64/ld-linux-x86-64.so.2')}
    def hook(name,args):
        if name.startswith(('os.exec','os.fork','os.spawn','os.posix_spawn','os.system','subprocess.',
                            'socket.','os.rename','os.link','os.symlink','os.chmod','os.remove')):
            raise RuntimeError(name)
        if name=='ctypes.dlopen' and args[0]:
            need(Path(args[0]).resolve()==s/'decoder.so','decoder')
        if name not in ('open','os.listdir','os.scandir') or isinstance(args[0],int):
            return
        f=Path(args[0] or '.').resolve()
        if name=='open' and args[2] & (os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC):
            need(f==cwd/'report.json','write')
        else:
            need(f.is_relative_to(e) or f.is_relative_to(origin) or f.is_relative_to(std)
                 or f in runtime,'unexpected read '+str(f))
    sys.addaudithook(hook)


def inspect_tree(path,approved):
    seal=read(path/'seal.json')
    need(sha(path/'manifest.json')==seal['manifest'] and seal['approval']==approved,'seal')
    index=read(path/'manifest.json')
    seen=set()
    for f in path.rglob('*'):
        need(not f.is_symlink(),'unexpected link')
        if f.is_file():
            need(not f.stat().st_mode&0o222,'writable input')
            k=str(f.relative_to(path))
            if k not in ('seal.json','manifest.json'):
                need(index.get(k)==[f.stat().st_size,sha(f)],'object mismatch '+k)
                seen.add(k)
    need(len(seen)==seal['files'] and seen==set(index),'missing raw evidence')
    return index,seal


def audit():
    cfg=chain(origin)
    approved=sha(e/'approval.json')
    files,seal=inspect_tree(e,approved)
    approval=read(e/'approval.json')
    need(approval['python']==sys.version and approval['program']==sys.executable and
         approval['lock']==LOCK and approval['parent']==MANIFEST and
         all(files.get(k)==v for k,v in approval['files'].items()),'approval')
    for k in (sys.executable,'/lib/x86_64-linux-gnu/libc.so.6','/lib64/ld-linux-x86-64.so.2'):
        need(sha(Path(k))==approval['tools'][k],'runtime drift')
    prev=read(old/'before.json')
    need(prev['tools']==approval['tools'] and approval['affinity']==read(old/'approval.json')['affinity'],
         'old tool or CPU mismatch')
    stamp=approval['ns']
    for name in BLOCKS:
        block=e/name
        index=read(block/'manifest.json')
        local=read(block/'seal.json')
        need(local['approval']==approved and sha(block/'manifest.json')==local['manifest']
             and len(index)==local['files'] and all(files[name+'/'+k]==v for k,v in index.items()),
             'block identity')
        for key in ('before','after'):
            observed=read(block/(key+'.json'))
            need(all(observed[k]==prev[k] for k in ('tools','python','cpu','kernel','affinity','quota')),
                 'machine drift')
            need(stamp<observed['ns'],'acquisition order')
            stamp=observed['ns']
        need(stamp<local['closed']<seal['closed'],'seal order')
        stamp=local['closed']
    return cfg,seal,approval


def review(cfg,seal,approval):
    import ctypes
    import identity
    from validate_ab import group
    from rules_ab import POLICY,PLAN,decision
    need(approval['policy']==PLAN and cfg['policy']==POLICY,'decision policy')
    out=dict(manifest=seal['manifest'],approval=seal['approval'],policy=PLAN,lock=LOCK,parent=MANIFEST,
             scan=cfg['scan'],sdk=cfg['sdk'],groups={},replay='pending')
    decoder=ctypes.CDLL(str(s/'decoder.so'))
    need(decoder.WebPGetDecoderVersion()==67072,'decoder version')
    for a in ARCHES:
        b,_=identity.build(old,a)
        need(identity.parents(s,a,read(s/a/'build.json'))==cfg['sdk'][a],'SDK')
        for g in GRADES:
            label=a+'-'+g
            lock=cfg['groups'][label]
            blocks={name:group(old,a,g,b,decoder,e/name,lock) for name in BLOCKS}
            verdicts={k:decision(*(block['cells'][k] for block in blocks.values())) for k in lock['thresholds']}
            need(len(verdicts)==(14 if g=='S1' else 18),'frozen cells')
            out['groups'][label]=dict(blocks=blocks,verdicts=verdicts,primary=verdicts[PLAN['primary']])
            print(label,len(verdicts),verdicts[PLAN['primary']],flush=True)
    need(set(out['groups'])==set(cfg['groups']),'group coverage')
    return out


if __name__=='__main__':
    isolate()
    result=review(*audit())
    put(Path('report.json'),result)

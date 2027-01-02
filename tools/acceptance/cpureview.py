# SPDX-License-Identifier: BSD-3-Clause
"""Join the ISA witness, frozen static executables and additional cold launches."""
from pathlib import Path
import cpu_extra
from sequence import read,need,digest


def review(e,index,machines,grid):
    d=e/'cpu'
    lock=read(d/'lock.json')
    jobs=read(d/'jobs.json')
    need(jobs==cpu_extra.plan() and len(jobs)==38,'cold-start roster')
    for n,h in lock['scripts'].items():
        need(digest(d/n)==h,'CPU control '+n)
        if n.endswith('.py'):
            need(h==digest(e/'tools/acceptance'/n),'approved CPU tool')
    expected={'trio.rgba':index['trio']}
    for name in ['1x1','4x2','3x17','17x3','4x4','5x5','kodim01']:
        expected[name+'.rgba']=index['pixels'][name+'.rgba']
    for p in ['A','B']:
        for group,apps in [('matrix',['direct','webp']),('grid',['assertions','ndebug']),
                           ('fault',['direct','webp'])]:
            for app in apps:
                tag=('fault-c' if app=='direct' else 'fault-webp') if group=='fault' else app
                expected[p+'-'+tag]=index[group+'-x86_64']['static'][p][app]
        expected[p+'-series']=digest(e/'x86_64'/p/'webp')
    need(lock['inputs']==expected and digest(d/'isa')==index['isa'],'static binary set')
    refs={}
    result={}
    for model,avx2 in [('Haswell-noTSX',1),('IvyBridge',0)]:
        base=d/model
        folder=base/'results'
        m=machines[model]
        cfg=lock['models'][model]
        vm=read(base/'vm.json')
        args=vm['argv']
        temp=Path(args[args.index('-initrd')+1]).parent
        need(args==[s.replace('{run}',str(temp)) for s in cfg['argv']] and args[args.index('-cpu')+1]==model
             and args[args.index('-accel')+1]=='tcg' and args[args.index('-nic')+1]=='none' and
             vm['status']==0 and lock['frozen']<vm['start']<vm['end'] and
             'Fault exit=0' in (base/'console.log').read_text(),'CPU guest')
        guest=read(folder/'guest.json')
        isa=read(folder/'isa.json')
        need(isa==m['isa']==dict(cpuid_avx2=avx2,xcr0_low=7,vpaddd_sigill=1-avx2) and
             guest['isa']==index['isa'] and guest['code']==digest(d/'cpu_guest.py') and
             guest['plan']==digest(d/'jobs.json') and guest['python']==cfg['python'] and
             ('avx2' in guest['cpu'].split())==bool(avx2),'independent CPU witness')
        kernel='AVX2' if avx2 else 'Scalar'
        need(m['kernels']['D/B']==m['kernels']['S/B']==kernel,'default dispatch')
        tree=guest['tree']
        need(tree==guest['before'] and all(tree[k]==v for k,v in expected.items()) and all(
             k=='lib' or k.startswith(('lib64/ld-linux','usr/lib/x86_64-linux-gnu/')) for k in set(tree)-set(expected))
             and not any('sharpyuv' in k for k in tree),'minimal runtime')
        observed={}
        end=0
        for j,run in zip(jobs,guest['runs'],strict=True):
            key=j['id']
            case=key[2:]
            f=folder/key
            need(run['id']==key and j['argv']==run['argv'] and not run['status']
                 and end<run['start']<run['end'] and not (f/'stderr').stat().st_size,'cold '+key)
            end=run['end']
            out={p.name:digest(p) for p in sorted((f/'files').iterdir()) if p.stat().st_size}
            if key.endswith('-grid'):
                h=digest(f/'stdout')
                need(not out and h==grid['runs']['014-baseline-F2-assertions-grid']['sha256'],'grid bytes')
                out={'grid':h}
            elif key.endswith('-valid'):
                n=106 if 'series' in key else 3
                need(set(out)=={str(i)+'.bin' for i in range(1,n+1)},'cold sequence')
            else:
                need(set(out)=={'result'},'cold output')
            need(refs.setdefault(case,out)==out,'CPU output '+key)
            observed[key]=dict(pid=run['pid'],exe=tree[j['argv'][0][1:]],outputs=out)
        result[model]=dict(isa=isa,dispatch=m['kernels'],jobs=observed,system=guest['uname'],
                           runtime={k:v for k,v in tree.items() if k not in expected})
    return result

# SPDX-License-Identifier: BSD-3-Clause
"""Gate selection on F0 self-tests and two independent upstream executions."""
import json
from pathlib import Path
from events import pair,check_calls,cal
from planes import discriminate,need
from roster import sha

def read(f):
    return json.loads(f.read_bytes())

def validate(e,run,arch,grade):
    d=e/arch
    b=read(d/'build.json')
    arm=arch=='aarch64'
    dyn=grade!='S1'
    data=run/'results'
    jobs=read(run/'jobs.json')['jobs']
    rows=[]
    controls={}
    known={}
    for j in jobs:
        k=j['id']
        c=j['case']
        folder=data/k
        t=read(folder/'trace.json')
        who=c['consumer']
        output=(folder/'output').read_bytes()
        stdout=(folder/'stdout').read_bytes()
        need(t['argv']==j['argv'] and t['id']==k and t['exit']==0 and
             t['maps']['files'][t['exe']]['sha256']==j['exe'],'screening identity')
        if dyn:
            sharp=b['A']['sharp']
            need(t['maps']['files'][sharp['path']]['sha256']==sharp['sha256'],'screen provider')
            syms=sharp['symbols']
            if who not in ('direct','client'):
                web=b['shared']['libwebp.so.7.2.0']
                need(t['maps']['files'][web['path']]['sha256']==web['sha256'],'screen WebP')
                syms=syms+web['symbols']
            link=None
        elif who=='client':
            link=d/'F0-link.map'
            syms=read(d/'F0-symbols.json')
        else:
            link=d/'A'/(who+'.map')
            syms=b['A'][who]['symbols']
        omit=j.get('omit','')
        pairs,events=pair(t,syms,'F1',link,omit)
        if who=='client':
            mode=c['sample']
            result=cal.validate(mode,stdout,output,events,arm)
            controls[k]=dict(mode=mode,result=result,rejected=cal.negatives(mode,stdout,output,events,arm))
            if omit=='residue':
                controls[k]['denied']=['F2','F3']
            continue
        if omit:
            need(output and k.startswith('F0-'),'omission control')
            controls[k]={'rejected':'no control' if omit=='all' else 'incomplete Sharp coverage'}
            continue
        count,kernel=check_calls(c,t,pairs,events,json.loads(stdout or b'{}'))
        if k.startswith('F0-'):
            controls[k]=dict(sample=c['sample'],count=count,kernel=kernel)
            continue
        key=(c['sample'],c['entry'],c['config'],c['repeat'])
        known.setdefault(key,[]).append((j['stage'],count,kernel,sha(output)))
        rows.append((c,output))
    need(len(controls)==(16 if dyn else 9) and len(known)==(33 if dyn else 28),'selection size')
    for pair_rows in known.values():
        a,b=pair_rows
        need(a[0]=='A1' and b[0]=='A2' and a[1:]==b[1:],'A/A drift')
    return dict(controls=controls,stable=len(known),differences=discriminate(rows,arm))

if __name__=='__main__':
    import sys
    for directory in Path(sys.argv[2]).glob('*-*'):
        if not (directory/'results').is_dir():
            continue
        arch,grade=directory.name.split('-')
        print(arch,grade,validate(Path(sys.argv[1]),directory,arch,grade)['stable'])

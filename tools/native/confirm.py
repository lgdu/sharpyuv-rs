#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Second implementation. Reads raw rows without the collector, scorer or first report."""
import hashlib
import json
import math
from fractions import Fraction
from pathlib import Path
from statistics import median
import sys
import zlib

e=Path(sys.argv[1]).resolve()
pictures=['gallery1','gallery5']+['kodim%02d'%n for n in range(1,25)]
names=['scan1','scan2','scan3','kodim01']


def require(ok):
    if not ok:
        raise ValueError('independent verification')


def load(f):
    return json.loads(zlib.decompress(f.read_bytes()))


def samples(mode,rows,child):
    if not rows:
        return {'cwebp/'+mode+'/process':child['end']-child['start']}
    if mode.startswith('photo_'):
        require(len(rows)==2 and [r['warm'] for r in rows]==[1,0])
        return {'photo/'+mode[6:]+'/warm':rows[1]['end']-rows[1]['start']}
    if mode=='duo':
        return {'duo/kodim01/two':max(r['end'] for r in rows[2:])-min(r['start'] for r in rows[2:])}
    out={}
    if mode!='serial':
        out[mode+'/scan1/first']=rows[0]['end']-rows[0]['start']
    for i,n in enumerate(names):
        values=[r['end']-r['start'] for r in rows if not r['warm'] and r['sample']==i]
        if values:
            out[mode+'/'+n+'/warm']=median(values)
    return out


def decision(changes,ppm):
    bound=Fraction(1000000+ppm,1000000)
    if len([x for x in changes if x>bound])>=5:
        return 'regression'
    if len([x for x in changes if x<1/bound])>=5:
        return 'gain'
    return 'inconclusive'


def grade(g):
    modes=['serial','duo','rgb','bgra','pad']+['photo_'+p for p in pictures]
    if g!='S1':
        modes+=names[:3]+pictures
    all_values={}
    refs={}
    for m in modes:
        for s in 'AB':
            for phase in ['F1','F2']:
                f=e/'raw/functional'/g/(s+'-'+phase+'-'+m+'.z')
                x=load(f)
                require(x['output']==refs.setdefault(m,x['output']))
                t=x['trace']
                require(not t['exit'] and not t['states'][-1]['probes'])
                got=[r['result'] for r in t['events'] if r['kind']=='return' and r['fn']=='SharpYuvConvert']
                n=len(x['stdout'].splitlines()) or 1
                require(got==([1]*n if phase=='F1' else []))
    for block in ('noise','main','repeat'):
        base=e/'raw'/block/g
        require(len(list(base.glob('*.z')))==12*len(modes))
        values={}
        for i in range(6):
            sides={}
            for slot in 'LR':
                cells={}
                for m in modes:
                    family='legacy' if m in modes[:5] else 'corpus'
                    raw=load(base/(block+'-'+family+str(i)+slot+'-'+m+'.z'))
                    child=raw['timer']
                    status=json.loads(child['raw'].splitlines()[1])
                    require(not child['before']['probes'] and not child['after']['probes']
                            and not child['changes'] and not child['exit'] and raw['output']==refs[m])
                    rows=[json.loads(p) for p in raw['stdout'].splitlines()]
                    cells.update(samples(m,rows,status))
                cells['photo/all26/warm']=math.prod(cells['photo/'+p+'/warm'] for p in pictures)**(1/26)
                sides[slot]=cells
            for k in sides['L']:
                values.setdefault(k,[]).append(Fraction(sides['R'][k])/Fraction(sides['L'][k]))
        all_values[block]=values
    result={}
    for key,noise in all_values['noise'].items():
        cap=math.ceil(max(max(x,1/x)-1 for x in noise)*1000000)
        votes=[]
        changes=[]
        for block in ('main','repeat'):
            pairs=all_values[block][key]
            votes.append(decision(pairs,cap))
            changes.append(round(100*float(median(pairs)-1),6))
        result[key]=[cap,*changes,votes[0] if votes[0]==votes[1] else 'unconfirmed']
    return result


require(not list(Path.cwd().iterdir()))
with open('independent.json','x') as f:
    json.dump({g:grade(g) for g in ('D1','D2','S1')},f,sort_keys=True,indent=2)

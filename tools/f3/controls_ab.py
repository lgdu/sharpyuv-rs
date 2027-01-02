# SPDX-License-Identifier: BSD-3-Clause
"""Exercise the frozen verifier on one altered field at a time, not on the signed inputs."""
from copy import deepcopy
from fractions import Fraction
from pathlib import Path
import sys

here=Path(__file__).resolve().parent
root=here.parent
s=root/'origin/evidence/scan'
sys.path[:0]=[str(root/'evidence/f3'),str(root/'origin/evidence/noise'),str(s/'tools/matrix'),str(s/'scans')]
from prepare_ab import read,need
from rules_ab import calculate,decision,outcome
from validate_ab import cover,roster
from negative import reject
from protocol import no_probes


def exercise(label,g,lock):
    out={}
    cap=lock['thresholds']['serial/kodim01/warm']
    exact=Fraction(1000000+cap,1000000)
    high=exact+Fraction(1,1000000)
    for k,values,expected in (
        ('equal upper',[exact]*6,'inconclusive'),('equal lower',[1/exact]*6,'inconclusive'),
        ('four above',[high]*4+[1]*2,'inconclusive'),('four below',[1/high]*4+[1]*2,'inconclusive'),
        ('five above',[high]*5+[1],'regression-retest'),('five below',[1/high]*5+[1],'gain-retest')):
        out[k]=outcome(values,cap)
        need(out[k]==expected,k)
    main=dict(threshold_ppm=cap,trigger='regression-retest')
    changed=dict(main,threshold_ppm=cap+1)
    reject(out,'moved boundary','moving threshold',decision,main,changed)
    reject(out,'too few pairs','invalid comparison block',outcome,[high]*5,cap)
    out['opposite direction']=decision(main,dict(main,trigger='gain-retest'))
    need(out['opposite direction']=='unconfirmed','direction changed')
    runs=g['blocks']['main']['timed']
    first=deepcopy(runs[0])
    first['provider']='B'
    reject(out,'A called B','unpaired provider',calculate,[first,*runs[1:]],lock['thresholds'])
    reject(out,'repeated slot','duplicate metric',calculate,[*runs,runs[-1]],lock['thresholds'])
    reject(out,'lost slot','incomplete pairs',calculate,runs[1:],lock['thresholds'])
    grade=label.split('-')[-1]
    ids=roster(grade)
    drop=runs[0]['id']
    reject(out,'shared F3 omission',f'coverage {[drop]} [] []',cover,grade,[k for k in ids if k!=drop])
    folder=root/'evidence/main/raw'/label
    before=read(folder/drop/'timer.json')
    gate=read(folder/'post-F1-gate/trace.json')
    live=next(t for t in gate['states'] if t['label']=='deny-F3')
    reject(out,'late live snapshot','function probe active',no_probes,dict(before,after=live))
    return out

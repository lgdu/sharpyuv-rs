# SPDX-License-Identifier: BSD-3-Clause
"""Single-fault copies reach the semantic parser, bypassing only the outer file hash."""
from copy import deepcopy
from sites import need
from count import count
from negative import flip,reject,stamp
from planes import compare,split
from events import pair,review


def check(negative,traces,prior,plane,webp,tool):
    t,sites,outer,inner=traces['scan3']
    previous,prev_sites,prev_outer,prev_inner=prior
    # The P0 F1 process really did encode the same request, without scan probes.
    reject(negative,'Stats only','missing formal scan evidence',count,previous,prev_sites,prev_outer,prev_inner)
    reject(negative,'old parser','tool identity',stamp,*tool)
    c,data=plane
    k=0
    for name,(w,h,_) in split(c,data).items():
        reject(negative,'plane '+name,name+' [0, 0]',compare,c,data,flip(data,k))
        k+=(w+8)*h
    reject(negative,'padding','padding Y',compare,c,data,flip(data,c['width']))
    c,encoded=webp
    reject(negative,'bitstream','WebP byte 12',compare,c,encoded,flip(encoded,12))

    def mutate(label,reason,fn,sample='scan3'):
        src,markers,a,b=traces[sample]
        copy=deepcopy(src)
        fn(copy,copy['scans'])
        reject(negative,label,reason,count,copy,markers,a,b)
    def find(rows,fn):
        return next(i for i,x in enumerate(rows) if x['fn']=='scan.'+fn)
    mutate('missing end','missing or unordered end',lambda _,r:r.pop(find(r,'end')))
    mutate('missing final end','missing or unordered end',lambda _,r:r.pop())
    mutate('missing start','incomplete full-frame imports',lambda _,r:r.pop(find(r,'import')))
    mutate('orphan end','unpaired scan events',lambda _,r:r.append(dict(r[-1],ns=r[-1]['ns']+1)))
    mutate('incomplete output','missing or unordered emit',lambda _,r:r.pop(-2))
    mutate('wrong band address','missing or wrong output band',lambda _,r:r[-2]['slices'].__setitem__(0,0))
    mutate('wrong thread','scan request identity',lambda _,r:r[1].update(tid=0))
    mutate('cross request','scan request identity',lambda _,r:r[2].update(id='another'))
    mutate('wrong PC','scan PC or binding',lambda _,r:r[-1].update(pc=0))
    mutate('wrong caller','scan caller',lambda _,r:r[-1].update(ret=0))
    mutate('outside outer','outside conversion',lambda v,r:r[-1].update(ns=v['stop']))
    mutate('reported loss','loss or absent log',lambda v,r:v.update(loss=1))
    mutate('count disagreement','GDB scan hit count',lambda v,r:v['scanner_hits'].update({'scan.end':4}))
    mutate('prediction as pass','missing or unordered preview',
           lambda _,r:r[1].update(ret=r[2]['ret'],origin=r[2]['origin']),'scan1')
    reject(negative,'lost API event','event count',pair,dict(t,events=t['events'][:-1]),[], 'F1')
    calibration=traces['residue'][0]
    for state in calibration['states']:
        if state['label'].startswith('deny-'):
            need(all(any(p[0]==op['bp'] for p in state['probes']) for op in calibration['changes']
                     if op.get('fn','').startswith('scan.')),'scanner residue')
            reject(negative,state['label'],'live probe',review.cleared,state)
    need('deny-F2' in negative and 'deny-F3' in negative,'residue controls')
    return {key:dict(function='pass',passes=None,reason=negative[key],
                     status='正式扫描次数未证实',id=src['id'],pid=src['pid'],
                     calls=1,diagnostic_passes=3) for key,src in
            [('Stats only',previous),('missing end',t),('missing final end',t)]}

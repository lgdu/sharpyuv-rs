# SPDX-License-Identifier: BSD-3-Clause
"""Plane, padding and byte-level comparisons, including upstream controls."""
from itertools import zip_longest
import struct

def need(ok, why):
    if not ok:
        raise ValueError(why)

def split(c,raw):
    w,h=c['width'],c['height']
    depth=c['params']['depth']
    unit=1 if depth==8 else 2
    pad=8 if c['consumer']=='direct' else 0
    out={}
    start=0
    for name in c['output']:
        width,height=((w+1)//2,(h+1)//2) if name in 'UV' else (w,h)
        stride=unit*width+pad
        end=start+height*stride
        need(end<=len(raw),'truncated '+name)
        data=raw[start:end]
        if pad:
            for col in range(pad):
                need(data[stride-pad+col::stride]==b'\xa5'*height,'padding '+name)
            data=b''.join(data[i:i+stride-pad] for i in range(0,len(data),stride))
        out[name]=(width,height,data)
        start=end
    need(start==len(raw),'plane length')
    return out

def difference(a,b,w,unit=1):
    if a==b:
        return dict(count=0,first=None)
    if unit==2:
        a,b=[struct.unpack('<%dH'%(len(d)//2),d) for d in (a,b)]
    diff=[i for i,(x,y) in enumerate(zip_longest(a,b)) if x!=y]
    i=diff[0]
    return dict(count=len(diff),first=[i%w,i//w],values=[d[i] if i<len(d) else None for d in (a,b)])

def compare(c,a,b):
    if c['output']=='WebP':
        need(len(a)>0 and len(b)>0,'empty WebP')
        if a!=b:
            i=next(i for i,(x,y) in enumerate(zip_longest(a,b)) if x!=y)
            raise ValueError('WebP byte '+str(i))
    else:
        left,right=split(c,a),split(c,b)
        for plane,(w,h,data) in left.items():
            diff=difference(data,right[plane][2],w,2 if c['params']['depth']==12 else 1)
            need(not diff['count'],plane+' '+str(diff['first']))

def discriminate(rows,arm):
    selected={}
    for c,raw in rows:
        k=(c['sample'],c['entry'],c['config'])
        if k in selected:
            need(selected[k][1]==raw,'unstable upstream '+str(k))
        selected[k]=(c,raw)
    def planes(n,entry='convert',config='main'):
        return split(*selected[n,entry,config])
    def delta(a,b):
        result={}
        for k,(w,h,p) in a.items():
            width,height,q=b[k]
            need(w<=width and h<=height,'crop')
            if width!=w or height!=h:
                q=b''.join(q[y*width:y*width+w] for y in range(h))
            result[k]=difference(p,q,w)
        return result
    def count(d):
        return sum(x['count'] for x in d.values())
    report={}
    for name in ['stripes','redblue']:
        d=delta(planes(name,'explicit'),planes(name,'explicit','off'))
        streams=[selected[name,'encode',mode][1] for mode in ['main','off']]
        need(count(d) and streams[0]!=streams[1],name+' insensitive')
        report[name]=dict(planes=d,stream=difference(*streams,max(map(len,streams))))
    report['matrix']=delta(planes('5x5'),planes('5x5',config='bt601'))
    need(count(report['matrix']),'matrix insensitive')
    for name in ['copy','wrong']:
        d=delta(planes('line'),planes(name))
        need(bool(count(d))==(name=='wrong'),'padding relation')
        report[name]=d
    for name in ['large','33x33']:
        d=delta(planes(name),planes(name,config='wide'))
        need(not count(d),'SIMD output')
        report[name]=d
    d=delta(planes('gradient'),planes('alpha'))
    ad=delta(planes('gradient','explicit'),planes('alpha','explicit'))
    need(not count(d) and ad['A']['count'],'alpha ineffective')
    report['alpha']=dict(direct=d,explicit=ad)
    report['hidden']=delta(planes('hidden','explicit'),planes('hidden2','explicit'))
    need(not report['hidden']['A']['count'] and count(report['hidden']),'hidden RGB ineffective')
    log=[planes('log100','options',m) for m in ['log','logwide']]
    report['point']=[struct.unpack_from('<H',a['Y'][2],2*(129*78+91))[0] for a in log]
    need(report['point']==([3341,3341] if arm else [3367,3341]),'arithmetic')
    return report

# SPDX-License-Identifier: BSD-3-Clause
"""Independent roster and deep checks on modified copies, outside the digest gate."""
from collections import Counter
from copy import deepcopy
import json

from spec import need
import check
import events


def reject(fn,reason,*args):
    try:
        fn(*args)
    except ValueError as err:
        need(str(err)==reason,'wrong rejection: '+str(err)+' vs '+reason)
        return dict(expected=reason,observed=str(err))
    raise ValueError('missed '+reason)


def roster(stage):
    entries=('convert','options','explicit','encode')
    items=[('F0','cal',m) for m in (['one'] if stage=='rollback' else
           ['one','zero','one','hundred','error','cold','policy','concurrent'])]
    for key in entries:
        items.append(('FI',key,'allocation'))
        if key in ('explicit','encode'):
            items.append(('FI',key,'external'))
        for phase in ('F1','F2'):
            items.append((phase,key,'normal'))
            if key in ('convert','options'):
                items.append((phase,key,'invalid'))
    return items


def coverage(keys,stage):
    actual=Counter(keys)
    required=Counter(roster(stage))
    need(not actual-required,'duplicate or extra request')
    need(not required-actual,'missing request')
    return {'/'.join(k):[required[k],actual[k]] for k in sorted(required)}


def independent(stage,expected,observed):
    plan=coverage(expected,stage)
    real=coverage(observed,stage)
    need(plan==real,'roster')
    return plan


def missing(stage,plan,actual):
    key=('FI','options','allocation')
    x,y=plan.copy(),actual.copy()
    x.remove(key)
    y.remove(key)
    need(Counter(x)==Counter(y),'common gap precondition')
    return dict(common=reject(independent,'missing request',stage,x,y),
                common_key=key,duplicate=reject(coverage,'duplicate or extra request',actual+[key],stage))


def compare(entry,got,want):
    actual,decoded=got
    expected,rgba=want
    need(actual and expected,'empty success')
    if entry=='encode':
        need(actual==expected,'WebP bytes')
        need(decoded==rgba,'decoded RGBA')
    else:
        for name,slice_ in zip('YUVA',(slice(25),slice(25,34),slice(34,43),slice(43,None))):
            need(actual[slice_]==expected[slice_],'plane '+name)


def changed(buf,n):
    return buf[:n]+bytes([buf[n]^1])+buf[n+1:]


def mutations(f,j,t,pairs,ev,owner,aux,src,decoder,chunks):
    """Use the real middle allocation failure, including its actual error, as the control."""
    result={}
    need(j['entry']=='encode' and j['mode']=='allocation','control input')
    def test(name,reason,trace=t,events_by_fn=pairs):
        result[name]=reject(check.inspect,reason,f,j,trace,events_by_fn,ev,owner,aux,src,decoder)
    def alter(name,reason,fn):
        copy=deepcopy(t)
        fn(copy)
        test(name,reason,copy)
    def pointer(trace,fn):
        ret,=[v for v in trace['allocations'][1]['events'] if v['kind']=='return' and v['fn']==fn]
        need(ret['result']==0,'expected NULL')
        ret['result']=1
    alter('malloc_nonnull','actual allocator return',lambda x:pointer(x,'malloc'))
    if j['provider']=='B':
        alter('rust_nonnull','Rust allocation result',lambda x:pointer(x,'__rust_alloc'))
    alter('late_probe','residual allocation binding',lambda x:x['allocations'][1]['changes'].pop())
    alter('substituted_control','wrong fault mechanism',lambda x:x['treatments'][0].update(kind='external'))
    alter('missing_fault','wrong fault count',lambda x:x['treatments'].clear())
    alloc=deepcopy(pairs)
    check.single(alloc,check.ALLOC,2)[1]['result']=0
    test('early_failure','YUVA allocated before SharpYUV',events_by_fn=alloc)
    err=deepcopy(pairs)
    err[check.ERROR]=[p for p in err[check.ERROR] if not p[0]['args'][1]]
    test('missing_mapping','missing or spurious OOM event',events_by_fn=err)
    test('fallback','ordinary YUV fallback',events_by_fn={**pairs,check.ORDINARY[0]:pairs[check.EX]})
    records=[json.loads(v) for v in (f/'stdout').read_bytes().splitlines()]
    pid=t['pid']
    for key,why,i,change in [('wrong_code','picture error code',2,dict(error=0)),
                            ('old_writer','unexpected writer output',2,dict(size=1)),
                            ('fresh_pid','request or process mismatch',3,dict(pid=pid+1)),
                            ('failed_recovery','recovery failed',3,dict(result=0)),
                            ('zero_success','valid encoded output',3,dict(bytes=0))]:
        begin,end=records[2*i-2:2*i]
        result[key]=reject(check.status,why,j,i,begin,dict(end,**change),pid)
    result['stale_recovery']=reject(compare,'WebP bytes','encode',chunks[0],chunks[2])
    raw,rgba=chunks[2]
    result['decoded']=reject(compare,'decoded RGBA','encode',(raw,changed(rgba,0)),chunks[2])
    missing_event=deepcopy(t)
    missing_event['events'].pop()
    result['lost_event']=reject(events.lifecycle,'event count',missing_event,'FI')
    return result


def planes(chunks):
    raw,_=chunks[2]
    return {k:reject(compare,'plane '+k,'explicit',(changed(raw,idx),None),chunks[2])
            for k,idx in zip('YUVA',(0,25,34,43))}


def residue(t,live):
    suspect=deepcopy(t)
    suspect['states'][1]['probes']=live['states'][1]['probes']
    need(suspect['states'][1]['probes'],'no residue')
    return reject(events.lifecycle,'live probe',suspect,'F2')

# SPDX-License-Identifier: BSD-3-Clause
"""Fail-closed parser for a single observed conversion. No access to Stats or samples."""
from collections import Counter
import re
from sites import need


def bindings(t):
    result={}
    for op in t['changes']:
        if op.get('kind')=='entry' and op['fn'].startswith('scan.'):
            result[op['fn']]=(op['bp'],op['addr'])
    return result


def backend(t,probes):
    """Cross-check all scanner bindings against GDB's own stop counters."""
    for state in t['states']:
        if state['label'] not in ('ready','stopped','deny-F2','deny-F3'):
            continue
        table={}
        number=None
        for line in state['raw'].splitlines():
            if line and line[0].isdigit():
                fields=line.split()
                number=None
                if fields[1]=='breakpoint':
                    number=int(fields[0])
                    need(fields[2:4]==['keep','y'] and number not in table,'GDB filters')
                    table[number]=[int(fields[4],16),0]
            elif number is not None and 'already hit' in line:
                table[number][1]=int(re.search(r'already hit (\d+)',line)[1])
        need(sorted(state['probes'])==sorted([n,p,True] for n,(p,_) in table.items()),'GDB raw list')
        counts=Counter(row['fn'] for row in t['scans']) if state['label']!='ready' else {}
        if state['label']=='stopped':
            need(t['scanner_hits']=={k:counts.get(k,0) for k in probes},'GDB scan hit count')
        for key,(bp,pc) in probes.items():
            need(table.get(bp)==[pc,counts.get(key,0)],'GDB scan hit count')


def decision(sums,limit,r):
    for i in range(1,min(r,3)):
        if sums[i]<limit or sums[i]>sums[i-1]:
            return i+1
    return 4


def count(t,sites,outer,inner):
    """The first full import opens a pass. Only its own post-flush decision closes it."""
    events=t.get('scans')
    if outer and not events:
        raise ValueError('missing formal scan evidence')
    need(events is not None and t['loss']==0 and t['method']=='all-stop/synchronous','loss or absent log')
    probe=bindings(t)
    specs={s['fn']:s for s in sites}
    need(probe.keys()==specs.keys(),'incomplete scan coverage')
    bias,={pc-specs[key]['va'] for key,(_,pc) in probe.items()}
    if outer is None:
        need(not events and inner is None,'scan without conversion')
        backend(t,probe)
        return None
    enter,leave=outer
    opt,done=inner
    need(enter['ns']<=opt['ns']<done['ns']<=leave['ns'] and enter['tid']==opt['tid']==t['pid'],
         'outer and options pairing')
    args=enter['args']
    w,h=args[13:15]
    rows,cw=(h+1)//2,(w+1)//2
    prev=opt['ns']
    seq=[]
    for ev in events:
        name=ev['fn']
        need(name in specs,'unknown scan probe')
        spec=specs[name]
        bp,pc=probe[name]
        need(ev['id']==t['id'] and ev['pid']==t['pid'] and ev['ticks']==t['ticks']
             and ev['tid']==enter['tid'],'scan request identity')
        need(prev<ev['ns']<done['ns'] and ev['sp']<opt['sp'],'outside conversion')
        prev=ev['ns']
        stack=[]
        for a in t['events']:
            if a['ns']>=prev:
                break
            if a['tid']==ev['tid']:
                if a['kind']=='enter':
                    stack.append([a['ret'],a['sp']+(8 if t['abi'].startswith('x86') else 0),a['fn']])
                elif a['kind']=='return':
                    stack.pop()
        need(ev['stack']==stack and stack[-1][2]==opt['fn'],'wrong outer frame')
        need(ev['pc']==pc and ev['probe']==[bp] and ev['entry']==spec['entry'],'scan PC or binding')
        role=name.split('.')[1]
        site=spec['full']
        if 'preview' in spec and ev['ret']==bias+spec['preview']['following']:
            role='preview'
            site=spec['preview']
        need(ev['ret']==bias+site['following'] and ev['origin']==site['origin'],'scan caller')
        seq.append(role)
    cursor=0

    def take(kind):
        nonlocal cursor
        need(cursor<len(seq) and seq[cursor]==kind,'missing or unordered '+kind)
        ev=events[cursor]
        cursor+=1
        return ev

    take('predict')
    # The fixed samples exercise either no preview, one icon window or the
    # five-window branch below the second-prediction threshold.
    need(w*h<512*1024,'unreviewed preview size')
    preview=None
    if w*h>=1024:
        preview=take('preview')
        need(preview['regs'][1]==4,'preview preparation')
    passes=[]
    pipeline=None
    next_r=None
    while True:
        prepare=take('prepare')
        work,r=prepare['regs'][:2]
        need(2<=r<=4 and (next_r is None or next_r==r),'unexpected replay decision')
        if pipeline is None:
            pipeline=work
        need(work==pipeline and (not preview or work!=preview['regs'][0]),'pipeline identity')
        first=cursor
        band=None
        for tick in range(rows+r):
            if tick<rows:
                imp=take('import')
                reg=imp['regs']
                if tick==0:
                    band=reg[3]
                need(reg[0]==work and reg[2:]==[tick,band] and imp['window'][2:]==[w,h,0,0,8],
                     'incomplete full-frame imports')
            if tick>=r:
                emit=take('emit')
                j=tick-r
                y,ys,u,us,v,vs=args[6:12]
                dst=emit['slices']
                need(emit['regs'][1]==band and dst[:2]==[y+j*2*ys,w] and
                     (dst[2:4]==[y+(j*2+1)*ys,w] if j*2+1<h else dst[3]==0) and
                     dst[4:]==[u+j*us,cw,v+j*vs,cw],'missing or wrong output band')
        stop=take('end')
        limit=6*2*cw*rows
        need(stop['regs'][1:3]==[limit,r] and len(stop['sums'])==4
             and not any(stop['sums'][r:]),'wrong post-sweep decision')
        need(all(ev['sp']==prepare['sp'] for ev in events[first:cursor]),'changed pipeline frame')
        passes.append(dict(begin=first,end=cursor-1,begin_ns=events[first]['ns'],end_ns=stop['ns'],
                           imports=rows,emits=rows))
        next_r=decision(stop['sums'],limit,r)
        if next_r==r:
            break
    need(cursor==len(events),'unpaired scan events')
    backend(t,probe)
    return dict(load_bias=bias,outer=[enter['ns'],leave['ns']],thread=enter['tid'],
                preview_prepare=int(preview is not None),pairs=passes,passes=len(passes))

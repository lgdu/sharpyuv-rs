# SPDX-License-Identifier: BSD-3-Clause
"""Read raw process observations. Addresses come from current mappings and GNU link maps."""
from collections import defaultdict
from functools import lru_cache
from pathlib import Path
import json
import sys
from planes import need
from roster import sha

TOOLS=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(TOOLS/'d1'),str(TOOLS/'static')]
import calibration as cal
import capture
import s_link
import review

EXPLICIT='WebPPictureSharpARGBToYUVA'
ENC='WebPEncode'
BT709=[11966,40254,4064,1048576,-6596,-22189,28784,8388608,28784,-26145,-2639,8388608]

def lifecycle(t,phase,residue=False):
    need(t['event_count']==len(t['events']),'event count')
    if phase=='F2':
        return review.lifecycle(t,phase)
    states=t['states']
    labels=['before','ready','stopped']+(['deny-F2','deny-F3'] if residue else [])+['cleared','after']
    need([s['label'] for s in states]==labels,'backend snapshots')
    times=[t['start'],states[0]['ns'],states[1]['ns'],t['resume'],t['stop'],
           *[s['ns'] for s in states[2:]],t['finish']]
    need(times==sorted(times),'backend interval')
    active,entries={},{}
    changes=iter(t['changes'])
    op=next(changes,None)
    previous=t['start']
    for state in states:
        while op and op['ns']<=state['ns']:
            n,pc,ns=op['bp'],op['addr'],op['ns']
            need(previous<=ns,'nonmonotonic probe')
            previous=ns
            if op['action']=='add':
                need(n not in active,'duplicate binding')
                active[n]=pc
                if op['kind']=='entry':
                    need(ns<t['resume'] and op['fn'] not in entries,'late binding')
                    entries[op['fn']]=pc
                else:
                    need(op['kind']=='return' and t['resume']<=ns<t['stop'],'return binding')
            else:
                need(op['action']=='delete' and active.pop(n,None)==pc,'binding deletion')
                if ns<t['stop']:
                    need(any(x['kind']=='kernel' and x['pc']==pc and x['ns']<=ns for x in t['events']),
                         'early function probe removal')
            op=next(changes,None)
        need(state['probes']==[[n,v,True] for n,v in active.items()],'effective probe list')
        if state['label'] in ['before','cleared','after']:
            review.cleared(state)
        if state['label'].startswith('deny'):
            review.reject('live probe',review.cleared,state)
    need(not active and op is None,'unreleased probe')
    return entries

@lru_cache(None)
def spans(f):
    return s_link.sections(f.read_text())

def pair(t,syms,phase,link=None,omit=''):
    entries=lifecycle(t,phase,omit=='residue')
    if phase=='F2':
        return None,[]
    want={}
    files=t['maps']['files']
    for s in syms:
        codes=files[s['path']]['code']
        addr,=[lo+s['offset']-off for lo,hi,off in codes if off<=s['offset']<off+hi-lo]
        want[s['fn']]=addr
        if 'special' in s:
            need(t['special']==addr+s['special'],'special init address')
    if omit=='all':
        need(not entries and not t['events'],'missing control negative')
        return {},[]
    if omit=='convert':
        need(entries=={k:v for k,v in want.items() if not k.startswith(cal.CONVERT)}
             and any(e['fn']==ENC for e in t['events']),'conversion exclusion')
    else:
        need(want==entries,'incomplete conversion coverage')
    if link:
        bias,={want[s['fn']]-s['va'] for s in syms}
        ranges=spans(link)
        def owner(addr):
            return s_link.owner(ranges,addr-bias)
        for name,address in entries.items():
            need(owner(address).startswith('libwebp.a(' if name.startswith('WebP') else 'libsharpyuv.a('),
                 'wrong static function origin')
    pairs=defaultdict(list)
    frames=defaultdict(list)
    sites={c['addr']:c['ns'] for c in t['changes'] if c.get('kind')=='return'}
    previous=t['resume']
    events=[]
    for ev in t['events']:
        e=dict(ev)
        events.append(e)
        stack=frames[e['tid']]
        fn,pc=e['fn'],e['pc']
        need(previous<=e['ns']<t['stop'],'event interval')
        previous=e['ns']
        if e['kind']=='return':
            need(stack,'orphan return')
            start=stack.pop()
            need(start['fn']==fn and start['ret']==pc and start['sp']+review.return_adjustment(t)==e['sp']
                 and sites[pc]<=e['ns'],'pairing')
            pairs[fn].append((start,e))
            continue
        need(pc==entries[fn],'execution address')
        caller,=[Path(k).name for k,v in files.items() if any(lo<=e['ret']<hi for lo,hi,_ in v['code'])]
        need(e['caller']==caller,'caller address')
        if link:
            e['caller']=owner(e['ret']-1)
        if fn in capture.KERNELS:
            need(e['kind']=='kernel' and stack and stack[-1]['fn'] in [cal.CONVERT,cal.OPTIONS],
                 'unattributed kernel')
        else:
            need(e['kind']=='enter','event direction')
            if fn==cal.INIT:
                value,=e['args']
                if e['caller'].startswith('libsharpyuv'):
                    need(value==t.get('special') and value and e['init']=='preserve','internal preservation')
                else:
                    need(e['init']==('callback' if value else 'disable'),'external policy')
            stack.append(e)
    need(not any(frames.values()),'missing return')
    return pairs,events

def check_calls(c,t,pairs,events,client):
    entry=c['entry']
    native=c['config'] not in ('noasm','logwide','wide')
    enc=entry in ['cwebp','encode','rgb','rgba']
    direct=entry in ['convert','options']
    if enc:
        need(len(pairs[ENC])==1,'WebPEncode control')
        start,end=pairs[ENC][0]
        need(end['result']==1 and start['tid']==t['pid'],'WebPEncode result')
        if entry=='encode':
            need(start['args']==[client['config'],client['picture']],'picture association')
        if entry=='cwebp':
            need(start['caller']=='cwebp' and events[0]==start and events[-1]==end,'control interval')
        if entry in ['rgb','rgba']:
            call,=pairs[ENC+entry.upper()]
            need(call[1]['result']==client['bytes'],'convenience result')
    elif entry=='explicit':
        fn=EXPLICIT if c['config']!='off' else 'WebPPictureARGBToYUVA'
        (start,end),=pairs[fn]
        need(start['args']==[client['picture']] and end['result']==1,'explicit conversion')
    outer=[p for fn in (cal.CONVERT,cal.OPTIONS) for p in pairs[fn] if not p[0]['caller'].startswith('libsharpyuv')]
    need(len(outer)==c['hit'],'conversion count')
    need(len(pairs[cal.CONVERT])==int(entry!='options')*c['hit'],'Convert count')
    kernels=[capture.KERNELS[x['fn']] for x in events if x['kind']=='kernel']
    if not outer:
        need(not kernels and not pairs[cal.OPTIONS],'orphan inner conversion')
        return 0,None
    (a,z),=outer
    need(z['result']==1 and a['tid']==t['pid'],'conversion status')
    if not direct:
        need(start['ns']<a['ns']<z['ns']<end['ns'] and a['caller'].startswith('libwebp.'),
             'unassociated conversion')
    args=a['args']
    w,h=c['width'],c['height']
    depth=c['params']['depth']
    step=6 if depth==12 else 4
    need(args[3:6]==[step,w*step,depth] and args[12:15]==[depth,w,h],'stride, depth or dimensions')
    matrix={'WebP':cal.WEBP,'601Limited':cal.BT601,'709Limited':BT709,'601Full12':cal.FULL12}[c['params']['matrix']]
    need(a['matrix']==matrix,'matrix')
    if depth==8:
        (get,ret),=pairs['SharpYuvGetConversionMatrix']
        need(get['args']==[{'bt601':1,'bt709':3}.get(c['config'],0)] and ret['result']==a['matrix_ptr'],
             'matrix provenance')
    for opt,r in pairs[cal.OPTIONS]:
        need(opt['args'][:15]==args[:15] and opt['matrix']==matrix and r['result']==1
             and opt['transfer']==(9 if depth==12 else 13),'options delegation')
    if direct:
        need(a['fn']==(cal.OPTIONS if entry=='options' else cal.CONVERT) and
             [args[i] for i in (6,8,10)]==[client[k] for k in ['y','u','v']],'direct buffers')
        src=client['src']
        need(args[:3]==[src+i*(2 if depth==12 else 1) for i in
                       ([2,1,0] if c['config']=='bgra' else [0,1,2])],'source buffer')
    else:
        need(args[:3]==[args[2]+2,args[2]+1,args[2]],'ARGB layout')
        if entry!='cwebp':
            need(args[2]==client['pixels'],'fresh ARGB')
        if entry=='explicit':
            need(args[6:12]==client['planes'][:6],'plane association')
    external=[e for e,r in pairs[cal.INIT] if e['init']!='preserve']
    need(len(external)==1 and external[0]['init']==('callback' if native else 'disable'),'CPU policy')
    expected=capture.expected_kernel(c['arch']=='aarch64',c['provider']=='B','native' if native else 'disabled',True)
    need(kernels==[expected],f'dispatch {kernels} expected {expected}')
    return len(outer),kernels[0]

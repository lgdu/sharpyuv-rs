# SPDX-License-Identifier: BSD-3-Clause
"""Verifier for backend state, request identity, ordering and the primary clocks."""
import json
from pathlib import Path
import struct
from collections import Counter
from prepare import need,read
from events import cal,capture
from count import count

NAMES=['scan1','scan2','scan3','kodim01']
SHAPES=[(39,31),(11,7),(22,18),(768,512)]
DIRECT={'rgb','bgra','pad'}
PAIRS=6


def sequence(mode):
    if mode=='gate':
        return [(2,0,0)]
    if mode=='duo':
        return [(3,w,lane) for w in (1,0) for lane in (0,1)]
    if mode=='serial':
        return [(k,int(i<2),0) for i in range(6) for k in range(3)]+[(3,1,0),(3,0,0)]
    if mode in DIRECT:
        return [(0,int(i<2),0) for i in range(6)]+[(3,1,0),(3,0,0)]
    return [(NAMES.index(mode),0,0)]


def roster(g):
    modes=['serial','duo','rgb','bgra','pad']+([] if g=='S1' else NAMES)
    blocks=[(p+'-'+phase,modes) for p in ('A','B') for phase in ('F1','F2')]
    blocks+=[('post-F1',['gate']),('post-F2',['serial']),('return-F2',modes)]
    for i in range(PAIRS):
        for side in (('left','right') if i%2==0 else ('right','left')):
            blocks.append((f'p{i:02d}'+side+'-AA',modes))
    return [k+'-'+mode for k,items in blocks for mode in items]


def cover(g,ids):
    expected=roster(g)
    diff=Counter(ids)
    missing=sorted(set(expected)-set(ids))
    extra=sorted(set(ids)-set(expected))
    dup=sorted(k for k,v in diff.items() if v!=1)
    need(not(missing or extra or dup),f'coverage {missing} {extra} {dup}')
    return dict(expected=len(expected),actual=len(ids),missing=missing,extra=extra,duplicate=dup)


def empty(s):
    need(not s['probes'] and s['raw'].strip()=='No breakpoints, watchpoints, tracepoints, or catchpoints.'
         and '<null>' in s['inferiors'],'function probe active')


def ledger(t):
    active={}
    records=[]
    for c in t['changes']:
        k=c['bp']
        if c['action']=='add':
            need(k not in active,'reused probe')
            active[k]=c
        else:
            need(k in active and active[k]['addr']==c['addr'],'unmatched removal')
            op=active.pop(k)
            f,offset=next((path,off+op['addr']-lo) for path,m in t['maps']['files'].items()
                          for lo,hi,off in m['code'] if lo<=op['addr']<hi)
            records.append(dict(session=t['session'],bp=k,id=t['id'],pid=t['pid'],start=op['ns'],stop=c['ns'],
                                fn=op['fn'],kind=op['kind'],path=f,offset=offset,image=t['maps']['files'][f]['sha256']))
    if active:
        raise ValueError('unreleased '+','.join(str(t['session'])+'/'+str(k) for k in sorted(active)))
    need(t['states'][0]['allowed'] and t['states'][-1]['allowed'],'exit denied')
    return records


def residue(t,sites,outer,inner):
    scan=count(t,sites,outer,inner)
    need(scan['passes']==3,'scan control')
    snapshots=[s for s in t['states'] if s['label'].startswith('deny-')]
    need([s['label'] for s in snapshots]==['deny-F2','deny-F3'],'missing live test')
    required={op['bp'] for op in t['changes'] if op.get('fn','').startswith(('scan.','WebPEncode'))}
    for s in snapshots:
        need(not s['allowed'] and len(required)>=6 and required<={k for k,pc,on in s['probes'] if on}
             and ' breakpoint ' in s['raw'],'live probes admitted')
    return dict(session=t['session'],id=t['id'],denied=['F2','F3'],bindings=sorted(required),
                cleared=t['states'][-1]['ns'],passes=scan['passes'])


def kernel_maps(raw,stat,tree,program,workers):
    # PERF_SAMPLE_TIME is appended to each administrative record. No sampling events.
    pid=stat['pid']
    need(stat['head']==len(raw) and stat['tail']==0,'mapping truncation')
    pos=0
    prev=stat['start']
    names=set()
    children=[]
    kinds=[]
    while pos<len(raw):
        tag,misc,size=struct.unpack_from('<IHH',raw,pos)
        need(size>=24 and size%8==0 and pos+size<=len(raw),'record bounds')
        rec=raw[pos:pos+size]
        pos+=size
        ns,=struct.unpack_from('<Q',rec,size-8)
        need(prev<=ns<=stat['end'] and struct.unpack_from('<I',rec,8)[0]==pid,'mapping lifetime')
        prev=ns
        kinds.append(tag)
        if tag==3:
            need(misc&8192 and rec[16:-8].split(b'\0')[0].decode()==Path(program).name,'exec comm')
        elif tag==10:
            _,tid,pc,n,off,major,minor,ino,_,prot,flags=struct.unpack_from('<IIQQQIIQQII',rec,8)
            file=rec[72:-8].split(b'\0')[0].decode()
            need(pc and n and prot&4 and tid==pid,'executable range')
            if file=='[vdso]':
                continue
            need(file in tree and tree[file]['dev']==[major,minor] and tree[file]['inode']==ino,
                 'MMAP2 file identity')
            names.add(file)
        elif tag==7:
            children.append(struct.unpack_from('<I',rec,16)[0])
        else:
            need(tag==4 and pos==len(raw),'lost or unsupported kernel event')
    need(kinds[0]==3 and kinds.count(3)==1 and kinds[-1]==4 and kinds.count(4)==1
         and program in names and sorted(workers)==sorted(children),'exec/exit identity')
    return {n:tree[n]['sha256'] for n in sorted(names)}


def no_probes(t):
    need('before' in t and 'after' in t and 'changes' in t,'missing timing gate')
    empty(t['before'])
    empty(t['after'])
    need(not t['changes'],'interval rebind')


def timer(folder,j,snap,b,rows,files):
    t=read(folder/'timer.json')
    raw=(folder/'clock.log').read_text().splitlines()
    stat=json.loads(raw[-1])
    pid=stat['pid']
    need(len(raw)==4 and int(raw[0].split()[0])==pid and int(raw[0].split()[21])>0 and
         raw[1].split()==['TracerPid:','0'] and raw[2].split()==['Cpus_allowed_list:','0'] and
         stat['cpu']==stat['status']==t['exit']==0 and stat['rss_kib']>0,'untraced pinned process')
    no_probes(t)
    need(t['id']==j['id'] and t['backend']=='16.3' and t['clock']=='CLOCK_MONOTONIC' and
         t['session']==snap['session'] and t['cmd']==['/clock',snap['root'],b['cwd'],
         '/results/'+j['id']+'/stdout','/results/'+j['id']+'/maps.bin',*j['argv']],'timing command')
    need(snap['start']<t['before']['ns']<=t['launch']<stat['start']<stat['end']<t['finish']
         <=t['after']['ns']<snap['stop'],'timer outside audit')
    workers={r['tid'] for r in rows if r['tid']!=pid}
    mapped=kernel_maps((folder/'maps.bin').read_bytes(),stat,snap['before'],j['argv'][0],workers)
    need(mapped==files,'timing image drift')
    mode=j['mode']
    if mode in NAMES:
        need(not rows,'CLI stdout')
    else:
        prev=[stat['start']]*2
        for r in rows:
            lane=r['lane']
            need(r['pid']==pid and prev[lane]<r['start']<r['end']<stat['end'],'API time')
            prev[lane]=r['end']
        if mode=='duo':
            for x,y in (rows[:2],rows[2:]):
                need(max(x['start'],y['start'])<min(x['end'],y['end']),'non-overlap')
    return dict(stat,ticks=int(raw[0].split()[21]),images=mapped,launch=t['launch'],finish=t['finish'],
                before=t['before']['ns'],after=t['after']['ns'])


def validate_rows(rows,mode,pid):
    if mode in NAMES:
        need(not rows,'CLI logs')
        return
    schedule=sequence(mode)
    need(len(rows)==len(schedule),'wrong request count')
    for i,(r,(k,warm,lane)) in enumerate(zip(rows,schedule)):
        w,h=SHAPES[k]
        step=3 if mode=='rgb' else 4
        need((r['i'],r['sample'],r['warm'],r['lane'],r['cpu'])==(i,k,warm,lane,lane)
             and r['step']==step and r['stride']==w*step+23*(mode=='pad')
             and r['result']==1 and r['error']==0 and r['pixels'] and r['size']>0
             and r['pid']==pid and (r['tid']!=pid)==(mode=='duo'),'request metadata')
        if mode not in DIRECT:
            need(r['fresh']==1 and r['writer'] and r['picture'] and r['config'],'stale picture')
    if mode not in DIRECT:
        for k in ('picture','config','writer'):
            need(len({r[k] for r in rows})==len(rows),'reused WebP state')
    need(len({r['tid'] for r in rows})==(2 if mode=='duo' else 1),'worker identity')


def verify_calls(t,mode,rows,pairs,events,provider):
    direct=mode in DIRECT
    cli=mode in NAMES
    conv=pairs[cal.CONVERT]
    n=len(sequence(mode))
    need(len(conv)==len(pairs[cal.OPTIONS])==len(pairs['SharpYuvGetConversionMatrix'])==n
         and len(pairs['WebPEncode'])==(0 if direct else n),'F1 count')
    kernel=[capture.KERNELS[x['fn']] for x in events if x['kind']=='kernel']
    need(kernel==[capture.expected_kernel(t['abi'].startswith('aarch64'),provider=='B','native',True)],
         'CPU kernel')
    policy=[x['init'] for x,z in pairs[cal.INIT] if x['init']!='preserve']
    need(policy==['callback']*(1 if direct else n),'CPU callback')
    windows=[]
    for i,(k,warm,lane) in enumerate(sequence(mode)):
        w,h=SHAPES[k]
        r={} if cli else rows[i]
        tid=t['pid'] if cli else r['tid']
        if direct:
            start,end=conv[i]
            need(start['caller'].startswith('direct'),'direct origin')
        else:
            (enc,ret),=[p for p in pairs['WebPEncode'] if cli or p[0]['args']==[r['config'],r['picture']]]
            need(enc['tid']==tid and ret['result']==1,'encoder return')
            if cli:
                need(enc['caller']=='cwebp' and events[0]==enc and events[-1]==ret,'cwebp interval')
            (start,end),=[p for p in conv if p[0]['tid']==tid and enc['ns']<p[0]['ns']<p[1]['ns']<ret['ns']]
            need(start['caller'].startswith('libwebp.'),'encoder origin')
            windows.append((enc['ns'],ret['ns']))
        (opt,done),=[p for p in pairs[cal.OPTIONS] if p[0]['tid']==tid and
                     start['ns']<p[0]['ns']<p[1]['ns']<end['ns']]
        args=start['args']
        need(start['tid']==tid and end['result']==done['result']==1 and
             opt['caller'].startswith('libsharpyuv') and args[:15]==opt['args'][:15] and
             start['matrix']==opt['matrix']==cal.WEBP and opt['transfer']==13 and
             args[3:6]==[r.get('step',4),r.get('stride',4*w),8] and args[12:15]==[8,w,h],
             'conversion arguments or return')
        if not cli:
            base=r['pixels']
            need(args[:3]==[base+j for j in ([0,1,2] if mode=='rgb' else [2,1,0])]
                 and args[6:12:2]==[r['y'],r['u'],r['v']],'buffer linkage')
    if mode=='duo':
        for x,y in (windows[:2],windows[2:]):
            need(max(x[0],y[0])<min(x[1],y[1]),'F1 concurrency')
    return kernel[0],n

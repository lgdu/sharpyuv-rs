# SPDX-License-Identifier: BSD-3-Clause
"""Reconstruct the A/A cells from process records. Ignore all prior timing summaries."""
import ctypes
from copy import deepcopy
import hashlib
from itertools import groupby
import json
from pathlib import Path
import sys
from prepare import ARCH,GRADES,read,sha,need
from protocol import (no_probes,cover,roster,ledger,empty,residue,timer,validate_rows,verify_calls,sequence,
                      NAMES,DIRECT,SHAPES,PAIRS)
from noise_rules import limits
from archive import fetch
from roster import decode
from planes import compare,split
from negative import reject,flip,stamp
import sites
import events
import identity


def machine(e,label,b):
    a,g=label.split('-')
    path=e/'raw'/label
    vm=read(path/'vm.json')
    guest=read(path/'machine.json')
    host=read(path/'host.json')
    approval=read(e/'approval.json')
    addr=approval['affinity'][a]
    need(host['mask']==addr and host['samples']==vm['samples'] and len(host['samples'])>1 and all(s['threads'] and host['start']<s['ns']<host['stop']
         and all(v==addr for v in s['threads'].values()) for s in host['samples']),'CPU affinity')
    args=vm['command']
    cpu='cortex-a72' if a=='aarch64' else 'Haswell-noTSX'
    need(host['status']==guest['exit']==0 and args[args.index('-accel')+1]=='tcg'
         and args[args.index('-cpu')+1]==cpu and args[args.index('-smp')+1]=='2'
         and args[args.index('-nic')+1]=='none' and guest['uname'][4]==a and
         'Matrix exit=0' in (path/'console.log').read_text(errors='replace'),'guest identity')
    need(read(e/'before.json')['ns']<host['start']<vm['started']<vm['ended']<host['stop']<
         read(e/'after.json')['ns'] and host['approval']==sha(e/'approval.json'),'machine order')
    kernel=args[args.index('-kernel')+1]
    need(all(vm['files'][k]==approval['tools'][k] for k in [args[0],kernel]) and
         host['boot']==vm['files'][args[args.index('-initrd')+1]],'kernel or VM')
    src='/workspace/m2/'+('arm3' if a=='aarch64' else 'has3')+'/initrd'
    expected={k:approval['tools'][src+k] for k in ['/usr/bin/gdb','/usr/bin/python3']}
    for name,f in [('build.json',e/a/'build.json'),('enter',e/a/'enter'),('clock',e/a/'clock'),
                   ('tools/d1/observe.py',e/'scan/tools/d1/observe.py'),('jobs.json',path/'jobs.json')]:
        expected['/'+name]=sha(f)
    for name in ['batch.py','guest.py','init']:
        expected['/'+name]=sha(e/'harness/matrix'/name)
    need(guest['files']==expected and vm['plan']==expected['/jobs.json'],'guest tool identity')
    return guest,dict(cpu=cpu,affinity=addr,uname=guest['uname'],clock='CLOCK_MONOTONIC',vcpus=2,
                      qemu=vm['files'][args[0]],kernel=vm['files'][kernel],gdb=expected['/usr/bin/gdb'],
                      quota=read(e/'before.json')['quota'],host=read(e/'before.json')['kernel'])


def selftest(e,root,j,b,g,t,arch):
    who=j['case']['consumer']
    control=who=='client'
    static=g=='S1'
    link=e/'scan'/arch/'F0-link.map' if static else None
    syms=read(e/arch/'F0-symbols.json') if static else list(b['A']['sharp']['symbols'])
    if not control:
        syms+=b['shared'][identity.WEB]['symbols']
    omit=j.get('omit','')
    pairs,ev=events.pair(t,syms,'F1',link,omit)
    raw=fetch(root.parent,read(root/'receipt.json')['records'][0]['output'])
    stdout=(root/'stdout').read_bytes()
    if control:
        mode=j['case']['sample']
        result=events.cal.validate(mode,stdout,raw,ev,arch=='aarch64')
        neg=events.cal.negatives(mode,stdout,raw,ev,arch=='aarch64')
        if omit:
            need([x['allowed'] for x in t['states'] if x['label'].startswith('deny-')]==[False,False],
                 'residue calibration')
        return dict(mode=mode,result=result,rejected=neg)
    if omit:
        need(raw and not pairs.get(events.cal.CONVERT),'F0 omission')
        return dict(omit=omit)
    return events.check_calls(j['case'],t,pairs,ev,{})


def output(path,mode,rows,decoder,cache):
    rec=read(path/'receipt.json')
    need(rec['id']==path.name and len(rec['records'])==len(sequence(mode)),'receipt')
    stream=hashlib.sha256()
    total=0
    for i,(k,warm,_) in enumerate(sequence(mode)):
        r=rec['records'][i]
        raw=fetch(path.parent,r['output'])
        need(raw and (not rows or rows[i]['size']==len(raw)),'length')
        w,h=SHAPES[k]
        if mode in DIRECT:
            c=dict(output='YUV',width=w,height=h,params=dict(depth=8),consumer='direct')
            split(c,raw)
        else:
            c=dict(output='WebP')
            need(decode(raw,w,h,decoder)==fetch(path.parent,r['rgba']),'decoded pixels')
        key=('direct' if mode in DIRECT else 'cli' if mode in NAMES else 'webp',k)
        compare(c,cache.setdefault(key,raw),raw)
        total+=len(raw)
        stream.update(raw)
    need(rec['sha256']==stream.hexdigest() and total==rec['bytes'],'stream digest')
    return rec


def controls(records,ids,g,cache):
    negative={}
    t,markers,outer,inner=records['gate']
    for fn in ['WebPEncode','scan.end']:
        change=next(op for op in t['changes'] if op.get('fn')==fn and op['kind']=='entry')
        bp=change['bp']
        altered=deepcopy(t)
        altered['changes']=[c for c in altered['changes'] if not (c['action']=='delete' and c['bp']==bp)]
        reject(negative,'missing '+fn+' removal','unreleased '+str(t['session'])+'/'+str(bp),ledger,altered)
    for s in t['states']:
        if s['label'].startswith('deny-'):
            reject(negative,s['label'],'function probe active',empty,s)
    broken=deepcopy(t)
    broken['scans'].pop()
    reject(negative,'incomplete sweep','missing or unordered end',residue,broken,markers,outer,inner)
    drop='A-F1-serial'
    reject(negative,'shared omission',f'coverage {[drop]} [] []',cover,g,[i for i in ids if i!=drop])
    reject(negative,'duplicate',f'coverage [] [] {[drop]}',cover,g,ids+[drop])
    rows=deepcopy(records['serial'])
    rows[1]['fresh']=0
    reject(negative,'stale ARGB','stale picture',validate_rows,rows,'serial',rows[0]['pid'])
    c=dict(output='YUV',width=39,height=31,params=dict(depth=8),consumer='direct')
    data=cache['direct',0]
    reject(negative,'changed plane','Y [0, 0]',compare,c,data,flip(data,0))
    data=cache['webp',2]
    reject(negative,'changed WebP','WebP byte 12',compare,dict(output='WebP'),data,flip(data,12))
    reject(negative,'old tool','tool identity',stamp,records['old'],records['approved'])
    clock=records['timer']
    reject(negative,'mid-run probe','interval rebind',no_probes,dict(clock,changes=[[clock['launch'],'created',1]]))
    reject(negative,'missing AA endpoint','missing timing gate',no_probes,{k:v for k,v in clock.items() if k!='after'})
    reject(negative,'still bound at launch','function probe active',no_probes,
           dict(clock,before=next(s for s in t['states'] if s['label']=='deny-F3')))
    return negative


def group(e,a,g,b,decoder):
    label=a+'-'+g
    s=e/'scan'
    run=e/'raw'/label
    guest,meta=machine(e,label,b)
    jobs=read(e/'expected'/(label+'.json'))
    need(read(run/'jobs.json')==dict(root=identity.ROOTS[g],jobs=jobs),'boot schedule')
    f0=[j for j in read(s/'checks'/(label+'.json')) if j['stage']=='F0']
    need(jobs[:len(f0)]==f0,'F0 authority')
    schedule=[j['id'] for j in jobs[len(f0):]]
    actual=[p.name for p in run.iterdir() if p.is_dir() and p.name!='blobs']
    coverage=dict(expected=cover(g,schedule),observed=cover(g,[n for n in actual if not n.startswith('F0-')]))
    need(schedule==roster(g) and sorted(actual)==sorted(j['id'] for j in jobs),'process roster')
    timeline=guest['start']
    session=None
    previous=None
    seen=set()
    functions={}
    images={}
    refs={}
    timed=[]
    steps={}
    calibration={}
    bindings=[]
    records=dict(old=(s/'tools/matrix/batch.p0').read_bytes(),approved=sha(e/'harness/matrix/batch.py'))
    controls_until=0
    for (stage,phase),jj in groupby(jobs,lambda j:(j['stage'],j['phase'])):
        batch=list(jj)
        snap=read(run/(stage+'-'+phase+'.json'))
        snap.update(root=identity.ROOTS[g],command=guest['command'])
        p=provider_for(stage)
        need(snap['provider']==p and snap['ids']==[j['id'] for j in batch] and
             timeline<snap['admit']['ns']<=snap['start']<snap['stop']<=snap['released']['ns']<guest['stop'],
             'stage association')
        if session is None:
            session=snap['session']
        need(session==snap['session'],'different observer')
        empty(snap['admit'])
        empty(snap['released'])
        tree=identity.runtime(b,g,p,snap)
        if stage!='F0':
            identity.installation(s,a,g,b,p,tree)
            if previous is not None:
                old,prior=previous
                delta={k for k in tree.keys()|old.keys() if tree.get(k)!=old.get(k)}
                allowed=set() if p==prior else {b[p][k]['path'] for k in
                        (('direct','webp') if g=='S1' else ('sharp',))}
                need(delta==allowed,'deployment drift')
            previous=tree,p
        timeline=snap['start']
        for j in batch:
            uid=j['id']
            path=run/uid
            c=j['case']
            who=c['consumer']
            need(c['provider']==p and tree[j['argv'][0]]['sha256']==j['exe'],'installed caller')
            if stage!='F0':
                mode=j['mode']
                need(c['grade']==g and c['arch']==a and not (path/'stderr').read_bytes(),'client logs')
                src=b['cwd']+'/inputs/'
                if who=='cwebp':
                    args=['-quiet','-q','75','-m','4','-sharp_yuv',src+mode+'.png','-o']
                else:
                    args=[mode,'measure' if phase=='AA' else 'check',*[src+n+'.rgba' for n in NAMES]]
                need(j['argv'][1:]==args+[b['cwd']+'/out/'+uid] and uid.endswith('-'+mode),'parameters')
                for k in args:
                    if k.startswith(src):
                        need(tree[k]['sha256']==sha(s/'inputs'/Path(k).name),'input')
                rows=[json.loads(v) for v in (path/'stdout').read_bytes().splitlines()]
                rec=output(path,mode,rows,decoder,refs)
                steps[mode]=sequence(mode)
            if phase=='AA':
                if 'timer' not in records:
                    records['timer']=read(path/'timer.json')
                stat=timer(path,j,snap,b,rows,images['A',mode])
                validate_rows(rows,mode,stat['pid'])
                need(stat['before']>max(timeline,controls_until) and stat['after']<snap['stop'],'AA overlap')
                ident=stat['pid'],stat['ticks']
                timed.append(dict(stat,id=uid,rows=rows,output=rec['sha256'],bytes=rec['bytes'],
                                  bindings=0,calls=None,passes=None,iterations=None))
                timeline=stat['after']
            else:
                t=read(path/'trace.json')
                need(t['id']==uid and t['argv']==j['argv'] and t['session']==session and t['exit']==0
                     and t['clock']=='CLOCK_MONOTONIC' and t['backend']=='16.3' and t['python']==sys.version
                     and timeline<t['start']<t['finish']<snap['stop'] and
                     t['maps']['files'][t['exe']]['sha256']==j['exe'],'observation identity')
                ident=t['pid'],t['ticks']
                timeline=t['finish']
                bindings.extend(ledger(t))
                if stage=='F0':
                    calibration[uid]=selftest(e,path,j,b,g,t,a)
                else:
                    validate_rows(rows,mode,t['pid'])
                    need(all(r['start']==r['end']==0 for r in rows),'functional clock enabled')
                    syms=identity.source(t,b,a,g,p,who,tree)
                    link=e/a/p/(who+'.map') if g=='S1' else None
                    markers=j.get('sites',[])
                    pairs,ev=events.pair(t,syms+markers,phase,link,j.get('omit',''))
                    current={k:m['sha256'] for k,m in t['maps']['files'].items()}
                    need(images.setdefault((p,mode),current)==current,'F1/F2 identity')
                    kernel=calls=None
                    if phase=='F1':
                        kernel,calls=verify_calls(t,mode,rows,pairs,ev,p)
                    if markers:
                        need(markers==read(e/a/'sites.json')['webp' if g=='S1' else 'sharp']['sites'],'sites')
                        records['gate']=(t,markers,pairs[events.cal.CONVERT][0],pairs[events.cal.OPTIONS][0])
                        gate=residue(*records['gate'])
                        controls_until=gate['cleared']
                    elif stage=='post':
                        need(t['start']>controls_until,'post-scan F2 order')
                        gate['fresh_F2']=uid
                    if stage=='A' and mode=='serial' and phase=='F1':
                        records['serial']=rows
                    functions[uid]=dict(calls=calls,kernel=kernel,program=j['exe'],images=current,
                         trace=sha(path/'trace.json'),output=rec['sha256'],pid=t['pid'],ticks=t['ticks'],
                         requests=len(sequence(mode)),argv=j['argv'])
            need(ident not in seen,'PID reuse')
            seen.add(ident)
        timeline=snap['released']['ns']
    need(len({(r['session'],r['bp']) for r in bindings})==len(bindings),'duplicate binding ID')
    negative=controls(records,schedule,g,refs)
    cells=limits(timed)
    need(len(cells)==(14 if g=='S1' else 18),'metric count')
    scan_ids={j['case']['sample']:j['id'] for j in read(s/'expected'/(label+'.json'))
              if j['stage']=='B' and j['phase']=='F1' and j['case']['entry']=='encode' and j['case']['hit']}
    return dict(machine=meta,coverage=coverage,controls=negative,functions=functions,calibration=calibration,
                bindings=bindings,gate=gate,timed=timed,cells=cells,modes=steps,scan_ids=scan_ids)


def provider_for(stage):
    return 'B' if stage in ('B','post') else 'A'


def review(e):
    s=e/'scan'
    decoder=ctypes.CDLL(str(s/'decoder.so'))
    need(decoder.WebPGetDecoderVersion()==67072,'decoder version')
    out=dict(manifest=sha(e/'manifest.json'),approval=sha(e/'approval.json'),scan=read(e/'scan-receipt.json')['id'],
             sdk={},groups={},replay='pending',B_timing=None,decision=None)
    for a in ARCH:
        b,_=identity.build(e,a)
        out['sdk'][a]=identity.parents(s,a,read(s/a/'build.json'))
        for name in ['sdk.tar.gz','libwebp.a','libwebp.so.7.2.0','cwebp','A/libsharpyuv.a','B/libsharpyuv.a',
                     'A/libsharpyuv.so.0.1.2','B/libsharpyuv.so.0.1.2']:
            need(sha(e/a/name)==sha(s/a/name),'parent archive')
        for k in ('webp','sharp'):
            need(json.loads(json.dumps(sites.locate(e,a,k)))==read(e/a/'sites.json')[k],'bad scan site')
        for g in GRADES:
            label=a+'-'+g
            out['groups'][label]=group(e,a,g,b,decoder)
            print(label,len(out['groups'][label]['timed']),'A/A processes',flush=True)
    return out

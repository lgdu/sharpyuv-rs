# SPDX-License-Identifier: BSD-3-Clause
"""Reconcile each encoder interval, active writer and WebP output. Reject invalid timing samples."""
import ctypes
import json
import sys
from pathlib import Path

HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE)]+[str(HERE.parent/k) for k in ('fault','matrix','d1','static')]
import jobs
import check
import provenance
import identity
from events import cal,capture
from spec import ARCH,ROOTS,SHARP,WEB,read,need,digest,sha
from roster import decode


def reject(reason,fn,*args):
    try:
        fn(*args)
    except ValueError as ex:
        need(str(ex)==reason,'wrong rejection '+str(ex))
        return reason
    raise ValueError('missed '+reason)


def hits(actual,expected):
    need(actual==expected,'unexpected conversion count')


def ids(x,y):
    need(x==y,'thread/picture mismatch')


def within(pairs,fn,outer):
    return [p for p in pairs.get(fn,[]) if p[0]['tid']==outer[0]['tid'] and check.inside(outer,p)]


def verify_series(f,j,t,obs,src,decoder,arm,avx2=True):
    pairs,events,_,_=obs
    known=j['mode']=='known'
    traced=j['phase']!='F2'
    n=1 if known else 106
    rows=sorted([json.loads(x) for x in (f/'stdout').read_bytes().splitlines()],key=lambda x:x['id'])
    need([v['id'] for v in rows]==list(range(1,n+1)) and not (f/'stderr').stat().st_size,'caller roster')
    need({x.name for x in (f/'files').iterdir()}=={str(i+1)+'.bin' for i in range(n)},'output set')
    expected=[1] if known else [1,3,4,5,105,106]
    for k in ('pic','writer','config'):
        need(len({rows[i-1][k] for i in expected})==len(expected),'object reuse')
    if not known:
        need(len({rows[-2]['tid'],rows[-1]['tid'],t['pid']})==3,'distinct workers')
    by_thread={}
    if traced:
        need(len(pairs['WebPEncode'])==n,'encoder count')
        for p in sorted(pairs['WebPEncode'],key=lambda p:p[0]['ns']):
            by_thread.setdefault(p[0]['tid'],[]).append(p)
        for fn in ('WebPPictureImportRGBA',cal.CONVERT,cal.OPTIONS):
            need(len(pairs[fn])==len(expected),'total calls '+fn)
    intervals=[]
    payload=[]
    result=[]
    total=0
    for row in rows:
        i=row['id']
        real=i in expected
        image=0 if i in (1,2,105) else 1 if i in (3,106) else 2
        need(row['image']==image and row['fresh']==real and row['parallel']==(i>=105)
             and row['result']==1 and row['argb'] and row['y'] and (row['tid']==t['pid'])==(i<105),
             'picture or caller state')
        if not real:
            initial=rows[0 if i==2 else 4]
            need(all(row[k]==initial[k] for k in ('pic','writer','config','argb','y')),'stale precondition')
        raw=(f/'files'/(str(i)+'.bin')).read_bytes()
        need(raw[:4]==b'RIFF' and row['size']==len(raw)==8+int.from_bytes(raw[4:8],'little'),'valid stream')
        decoded=decode(raw,5,5,decoder)
        pixels=src[image*100:(image+1)*100]
        need(decoded[3::4]==pixels[3::4],'image alpha')
        if (f/'decoded').is_dir():
            need((f/'decoded'/str(i)).read_bytes()==decoded,'decoded original')
        payload.append((raw,decoded))
        item=dict(id=i,tid=row['tid'],pid=t['pid'],ticks=t['ticks'],image=image,picture=row['pic'],
                  input=sha(pixels),bytes=len(raw),webp=sha(raw),rgba=sha(decoded),expected=int(real),actual=None)
        if traced:
            outer=by_thread[row['tid']].pop(0)
            a,z=outer
            ids(a['args'],[row['config'],row['pic']])
            pre,post=check.picture(a),check.picture(z)
            need(pre['width']==pre['height']==5 and pre['argb']==row['argb'] and pre['use']==real and
                 pre['step']==5 and not pre['error'] and post['planes'][0]==row['y'] and not post['error']
                 and not post['use'] and z['result']==1,'picture at encoder')
            need(a['writer']==z['writer']==row['writer'] and not a['size'] and z['size']==len(raw)
                 and z['data']==raw.hex(),'writer association')
            if real:
                imp,=[p for p in pairs['WebPPictureImportRGBA'] if p[0]['args']==[row['pic']]]
                need(imp[1]['result']==1 and imp[1]['ns']<a['ns'] and imp[0]['stride']==20 and
                     imp[0]['input']==pixels.hex() and not any(pre['planes']),'new ARGB')
            else:
                need(min(pre['planes'])>0 and pre['planes']==post['planes'],'complete YUVA')
            cv=within(pairs,cal.CONVERT,outer)
            op=within(pairs,cal.OPTIONS,outer)
            hits(len(cv),int(real))
            hits(len(op),int(real))
            total+=len(cv)
            item.update(start=a['ns'],stop=z['ns'],actual=len(cv))
            if real:
                x,r=cv[0]
                inner=op[0]
                need(check.inside(cv[0],inner) and r['result']==inner[1]['result']==1
                     and x['caller'].startswith('libwebp') and x['matrix']==inner[0]['matrix']==cal.WEBP
                     and x['args'][:15]==inner[0]['args'][:15] and x['args'][3:6]==[4,20,8]
                     and x['args'][:3]==[row['argb']+v for v in (2,1,0)]
                     and x['args'][6:12]==post['planes'][:6] and x['args'][12:15]==[8,5,5],'conversion arguments')
                policy,=[p[0] for p in within(pairs,cal.INIT,outer) if p[0]['init']!='preserve']
                need(policy['caller'].startswith('libwebp') and policy['init']=='callback' and
                     policy['ns']<x['ns'],'external initialization')
                kernels={capture.KERNELS[v['fn']] for v in events if v['tid']==a['tid'] and
                         v['kind']=='kernel' and x['ns']<v['ns']<r['ns']}
                need(kernels=={capture.expected_kernel(arm,j['provider']=='B','auto',avx2)},'dispatch')
                item.update(sharp=x['pc'],kernel=next(iter(kernels)))
            if i>=105:
                intervals.append((a['ns'],z['ns']))
        result.append(item)
    controls={}
    if not known:
        for i in range(n):
            need(payload[i]==payload[[0,2,3][rows[i]['image']]],'serial vs parallel or stale')
        if traced:
            need(max(x[0] for x in intervals)<min(x[1] for x in intervals),'no worker overlap')
            counts=[v['actual'] for v in result]
            need(counts[:3]==[1,0,1] and counts[4:104]==[1]+[0]*99 and total==6,'stale sequence')
            controls['reuse100']=reject('unexpected conversion count',hits,counts[4:104],[1]*100)
            controls['ready']=reject('unexpected conversion count',hits,counts[1],1)
            controls['swapped']=reject('thread/picture mismatch',ids,rows[-1]['pic'],rows[-2]['pic'])
    return dict(records=result,controls=controls),payload


def assess(e,a,g,vm):
    lock=read(e/'freeze.json')
    d=e/a
    b=read(d/'build.json')
    planned=jobs.schedule(b,g)
    need(planned==read(d/(g+'.json')) and read(vm/'plan.json')==
         dict(arch=a,grade=g,jobs=planned,root=ROOTS[g],pilot=False),'plan')
    data=vm/'results'
    m=read(data/'machine.json')
    meta=read(vm/'vm.json')
    approved=lock['guest'][a]
    args=meta['command']
    avx2=args[args.index('-cpu')+1]=='Haswell-noTSX'
    need(('avx2' in m['cpu'].split())==avx2,'model features')
    prefix=Path(args[args.index('-initrd')+1]).parent
    need(meta['status']==0 and 'Fault exit=0' in (vm/'console.log').read_text() and
         args==[k.replace('{run}',str(prefix)) for k in approved['command']] and
         lock['time_ns']<meta['start_ns']<meta['end_ns'] and m['uname'][4]==a and m['gdb']==approved['gdb']
         and m['interpreter']==approved['python'] and m['python']==lock['python']
         and m['observer']==digest(e/'tools/d1/observe.py') and m['wrapper']==digest(d/'enter')
         and m['build']==digest(d/'build.json') and m['plan']==meta['plan']==digest(vm/'plan.json')
         and m['suite']=={n:digest(e/'tools/fault'/n) for n in ('spec.py','guest.py','inject.py')}
         and meta['version']==approved['version'],'VM identity')
    for k,h in meta['files'].items():
        if k!=str(prefix/'boot.cpio'):
            need(lock['binaries'][k]==h,'runtime tool')
    decoder=ctypes.CDLL(str(e/'decoder.so'))
    src=(e/'trio.rgba').read_bytes()
    need(len(src)==300 and [sha(src[i:i+100]) for i in [0,100,200]]==read(e/'inputs.json'),'input')
    for obj,name in [(b['shared']['webp'],'webp'),(b['shared'][WEB],WEB)]:
        identity.elf(d,d/name,obj,a)
    links={}
    for p in ['A','B']:
        for n,key in [('webp','webp'),(SHARP,'sharp')]:
            identity.elf(d,d/p/n,b[p][key],a)
        links[p]=identity.static_sources(d,b,p,'webp')
    baseline=None
    prev=None
    observed={}
    trace={}
    old=0
    stages=['A','B','swap' if g=='S1' else 'rollback']
    for stage in stages:
        subset=[j for j in planned if j['stage']==stage]
        snap=read(data/(stage+'.json'))
        need(old<snap['start'] and not snap['status'] and snap['ids']==[j['id'] for j in subset],'stage')
        tree=provenance.tree(e,a,g,b,stage,snap)
        if prev:
            changed={k for k in tree if tree[k]!=prev[k]}
            allow=['/external/webp','/external/direct','/upstream/client'] if g=='S1' else ['/dynamic/lib/'+SHARP]
            need(changed=={b['cwd']+s for s in allow},'upgrade boundary')
        prev=tree
        old=snap['start']
        for j in subset:
            f=data/j['id']
            t=read(f/'trace.json')
            need(old<t['start']<t['finish']<snap['stop'] and t['backend']=='16.3','time or backend')
            old=t['finish']
            obs=provenance.process(d,g,b,j,t,tree)
            if j['who']=='client':
                observed[j['id']]=provenance.calibrate(f,j,t,obs[1],a=='aarch64',avx2)
            else:
                record,outputs=verify_series(f,j,t,obs,src,decoder,a=='aarch64',avx2)
                observed[j['id']]=record
                if j['mode']=='series':
                    if baseline is None:
                        baseline=outputs
                    need(outputs==baseline,'A/B, F1/F2 or rollback')
                    trace[stage,j['phase']]=(t,tree)
        old=snap['stop']
    reason='wrong executable' if g=='S1' else 'wrong SharpYUV'
    wrong,installed=trace[stages[-1],'F2']
    need(trace['B','F1'][0]['exe']==wrong['exe'],'same-path precondition')
    rejected=reject(reason,identity.source,wrong,b,a,g,'B','webp',installed)
    return dict(id=a+'-'+g,observed=observed,wrong_phase=rejected,links=links if g=='S1' else None,
                binary={p:b[p if g=='S1' else 'shared']['webp']['sha256'] for p in ('A','B')})

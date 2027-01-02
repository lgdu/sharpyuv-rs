# SPDX-License-Identifier: BSD-3-Clause
"""Replay §6 on raw requests. A function result and a count are independent claims."""
import ctypes
import hashlib
import json
from pathlib import Path
import sys
from collections import Counter
from itertools import groupby
from sites import ARCHES, GRADES, need, locate, read, sha

import events
import identity
import observed
import result
import screen
from archive import fetch
from planes import compare
from roster import decode
from coverage6 import audit,inputs,key
from controls import check
from count import count


def call(t,c,syms,link,client,extra=(),omit=''):
    pairs,rows=events.pair(t,syms+list(extra),c['phase'],link,omit)
    if c['phase']=='F2':
        need(not t.get('scans') and not t.get('scanner_hits') and not t.get('loss'),'F2 scanner')
        return None,None,None,None
    hits,kernel=events.check_calls(c,t,pairs,rows,client)
    if not hits:
        return 0,None,None,None
    inner,=pairs[events.cal.OPTIONS]
    outer,=pairs[events.cal.CONVERT] or [inner]
    return hits,kernel,outer,inner


def reference(e,run,job,b,decoder,samples,repeats):
    folder=run/job['id']
    t=read(folder/'trace.json')
    c=job['case']
    a,g,p=c['arch'],c['grade'],c['provider']
    snap=read(run/(job['stage']+'-'+job['phase']+'.json'))
    tree=identity.runtime(b,g,p,snap)
    identity.installation(e,a,g,b,p,tree)
    row,client,r=observed.facts(e,folder,t,snap,samples,b,a,g,repeats)
    need({**row,'hit':int(c['sample']!='4x2')}==c and t['argv']==job['argv'],'P0 reference')
    syms=identity.source(t,b,a,g,p,c['consumer'],tree)
    link=e/a/p/(c['consumer']+'.map') if g=='S1' else None
    hits,kernel,outer,inner=call(t,c,syms,link,client)
    if c['output']=='WebP':
        need(decode(fetch(e,r['output']),c['width'],c['height'],decoder)==fetch(e,r['rgba']),'P0 decoder')
    return r,(t,[],outer,inner),kernel


def preflight(e,arch,g):
    label=arch+'-'+g
    run=e/'screen'/label
    freeze=read(e/'freeze.json')
    b=read(e/arch/'build.json')
    machine=result.machine(e,run,arch,g,b,freeze)
    need(read(run/'jobs.json')['jobs']==read(e/'checks'/(label+'.json')),'F0 schedule')
    checks=screen.validate(e,run,arch,g)
    need(checks==read(e/'preflight.json')['selection'][label],'changed F0 or A/A')
    return machine,checks


def coverage(e,run,jobs,b,samples,a,g,negative):
    # Independently reconstruct both rosters before matching any result.
    plan=[key(j['stage'],j['case']) for j in jobs]
    actual=[]
    recovered={}
    repeats=Counter()
    for path in sorted(p for p in run.iterdir() if p.is_dir()):
        stage,phase,_=path.name.split('-')
        snap=read(run/(stage+'-'+phase+'.json'))
        t=read(path/'trace.json')
        row,client,r=observed.facts(e,path,t,snap,samples,b,a,g,repeats)
        actual.append(key(stage,row))
        recovered[path.name]=(t,row,client,r)
    cover=audit(g,plan,actual,negative)
    need(sorted(recovered)==sorted(j['id'] for j in jobs),'IDs')
    return cover,recovered


def group(e,a,g,b,maps,diag,locations,decoder):
    label=a+'-'+g
    checks,selection=preflight(e,a,g)
    run=e/'raw'/label
    meta=result.machine(e,run,a,g,b,read(e/'freeze.json'))
    need(meta==checks,'preflight VM drift')
    jobs=read(e/'expected'/(label+'.json'))
    need(read(run/'jobs.json')==dict(root=identity.ROOTS[g],jobs=jobs),'VM job substitution')
    samples=read(e/'samples.json')
    negative={}
    cover,rows=coverage(e,run,jobs,b,samples,a,g,negative)
    p0={j['id']:j for j in read(e/'prior/expected'/(label+'.json'))}
    refs={}
    repeats=Counter()
    traces={}
    overlap=[]
    calibrations={}
    results=[]
    payloads={}
    sessions=set()
    pids=set()
    last=0
    installed=None
    need([k for k,_ in groupby(jobs,lambda j:(j['stage'],j['phase']))]==
         [('cal','F1'),('B','F1'),('overlap','F1'),('B','F2')],'stage schedule')
    for (stage,phase),batch in groupby(jobs,lambda j:(j['stage'],j['phase'])):
        batch=list(batch)
        block=stage+'-'+phase
        snap=read(run/(block+'.json'))
        dual=stage=='overlap'
        commands=[snap['command']]
        if dual:
            commands=[snap['command'][:-2]+['-iex',f'set $lane={i}']+snap['command'][-2:] for i in range(2)]
        need(snap['commands']==commands and snap['ids']==[j['id'] for j in batch]
             and snap['start']>last and snap['before']==snap['after'],'block identity')
        for suffix in (['0','1'] if dual else ['']):
            need((run/(block+suffix+'.ok')).is_file() and (run/(block+suffix+'.log')).is_file(),'GDB exit')
        tree=identity.runtime(b,g,'B',snap)
        identity.installation(e,a,g,b,'B',tree)
        need(installed is None or tree==installed,'installed file drift')
        installed=tree
        last=snap['start']
        current=set()
        for j in batch:
            uid=j['id']
            t,row,client,r=rows[uid]
            c=j['case']
            name,entry,who=c['sample'],c['entry'],c['consumer']
            need({**row,'hit':int(name!='4x2')}==c and c['config']=='main' and c['provider']=='B'
                 and t['argv']==j['argv'] and t['abi']==a+'-linux-gnu' and t['backend']=='16.3'
                 and t['clock']=='CLOCK_MONOTONIC' and t['python']==read(e/'freeze.json')['python'],
                 'request or interpreter')
            need(last<t['start']<t['finish']<snap['stop'] and (t['pid'],t['ticks']) not in pids
                 and t['session'] not in sessions,'process identity or order')
            pids.add((t['pid'],t['ticks']))
            current.add(t['session'])
            if not dual:
                last=t['finish']
            syms=identity.source(t,b,a,g,'B',who,tree)
            need(j['exe']==t['maps']['files'][t['exe']]['sha256'],'executable')
            obj=who if g=='S1' else 'sharp'
            link=e/a/'B'/(who+'.map') if g=='S1' else None
            spec=locations[obj]
            sites=spec['sites']
            need(j['sites']==sites and t['maps']['files'][sites[0]['path']]['sha256']==spec['sha256'],
                 'probe source')
            hits,kernel,outer,inner=call(t,c,syms,link,client,sites,j['omit'])
            # Re-parse both P0 providers. The extra direct WithOptions cases
            # use the identical Convert pixels and planes as their reference.
            ref=j['reference']
            base=p0[ref]
            need(base['stage']=='B' and base['phase']=='F1' and base['exe']==j['exe'] and
                 dict(base['case'],entry=entry,phase=phase)==c and
                 base['case']['entry']==('convert' if entry=='options' else entry),'wrong comparator')
            for provider in ('A','B'):
                rid=provider+'-'+phase+'-'+ref.split('-')[-1]
                if rid not in refs:
                    refs[rid]=reference(e,e/'prior'/label,p0[rid],b,decoder,samples,repeats)
                rr,original,dispatch=refs[rid]
                result.compare_payload(e,c,r,rr)
                if provider=='B':
                    need(dispatch==kernel,'P0 dispatch mismatch')
            raw=fetch(e,r['output'])
            if c['output']=='WebP':
                need(decode(raw,c['width'],c['height'],decoder)==fetch(e,r['rgba']),'decoded RGBA')
            if phase=='F2' or dual:
                result.compare_payload(e,c,r,payloads[name,entry])
            if stage=='B' and phase=='F1':
                payloads[name,entry]=r
            formal=None
            diagnostic=diag.get(name)
            witness=None
            if phase=='F1':
                if hits:
                    pixels=bytearray((e/'inputs'/(name+'.rgba')).read_bytes())
                    if who!='direct':
                        pixels[0::4],pixels[2::4]=pixels[2::4],pixels[0::4]
                    need(hashlib.sha256(pixels).hexdigest()==t['source_bytes'],'actual input')
                formal=count(t,sites,outer,inner)
                if diagnostic:
                    need(formal and formal['passes']==diagnostic['passes'] and
                         kernel==diagnostic['backend'].upper() and c['pixels']==diagnostic['pixels'],
                         'calibration disagreement')
                    if stage=='cal':
                        calibrations[name,entry]=uid
                    witness=calibrations[name,entry]
                if dual:
                    overlap.append((formal['pairs'][0]['begin_ns'],t['barrier'],formal['pairs'][-1]['end_ns']))
                if stage=='B' and entry=='encode' and diagnostic:
                    traces[name]=(t,sites,outer,inner)
                    if name=='scan3':
                        prior=original
                        webp=c,raw
                if stage=='B' and entry=='convert' and name=='scan3':
                    plane=c,raw
                if j['omit']=='residue':
                    traces['residue']=(t,sites,outer,inner)
            results.append(dict(id=uid,stage=stage,phase=phase,entry=entry,sample=name,
                pid=t['pid'],ticks=t['ticks'],session=t['session'],trace=r['trace'],exe=j['exe'],
                image=spec['sha256'],path=sites[0]['path'],reference=ref,output=r['output'],
                rgba=r.get('rgba'),function='pass',calls=hits,kernel=kernel,
                arithmetic='Native' if hits else None,diagnostic=diagnostic and diagnostic['id'],
                calibration=witness,events=len(t['scans']),formal=formal,formal_iterations=None,
                status='unprobed' if phase=='F2' else 'bypass' if not hits else
                       'calibration' if stage=='cal' else 'observed'))
        need(len(current)==(2 if dual else 1),'GDB sessions')
        sessions.update(current)
        last=snap['stop']
    need(len(overlap)==2 and max(s for s,_,_ in overlap)<=min(m for _,m,_ in overlap)
         and max(m for _,m,_ in overlap)<min(t for _,_,t in overlap),'overlap not observed')
    evidence=check(negative,traces,prior,plane,webp,
                   ((e/'tools/matrix/batch.p0').read_bytes(),sha(e/'tools/matrix/batch.py')))
    observed_rows=[r for r in results if r['status']=='observed']
    counts=Counter(r['formal']['passes'] for r in observed_rows)
    return dict(machine=meta,F0=selection,coverage=cover,controls=negative,withdrawn=evidence,
                distribution={str(k):v for k,v in counts.items()},passes=sum(k*v for k,v in counts.items()),
                conversions=len(observed_rows),calibrations=len(calibrations),overlap=overlap,
                bypass=sum(r['status']=='bypass' for r in results),F2=len(payloads),
                scanner_events=sum(r['events'] for r in observed_rows),rows=sorted(results,key=lambda r:r['id']))


def review(e):
    freeze=read(e/'freeze.json')
    decoder=ctypes.CDLL(str(e/'decoder.so'))
    need(decoder.WebPGetDecoderVersion()==freeze['decoder']==67072,'decoder version')
    report=dict(P0=read(e/'p0.json')['id'],approval=sha(e/'approval.json'),manifest=sha(e/'manifest.json'),
                evidence_id=read(e/'approval.json')['version'],F3=None,architectures={},groups={},
                replay='pending',scope='§6 formal scans only')
    for a in ARCHES:
        b,maps=identity.build(e,a)
        source=identity.parents(e,a,b)
        build=read(e/a/'parent-d1-candidate-build.json')
        for k in ['src/engine.rs','src/lib.rs','capi/src/cpu.rs','capi/src/lib.rs','tools/matrix/select.rs']:
            path=e/('diagnostic/'+k if k.startswith('src/') else k.replace('capi/src','adapter'))
            need(build['files'][k]==sha(path),'candidate source '+k)
        loc=read(e/'locations'/a/'sites.json')
        for obj in ('sharp','direct','webp'):
            spec=locate(e,a,obj)
            need(json.loads(json.dumps(spec))==loc[obj],'ELF bindings')
            if obj!='sharp':
                spans=events.spans(e/a/'B'/(obj+'.map'))
                for pc in [spec['argb8'],spec['sample']]+[s['va'] for s in spec['sites']]:
                    member=events.s_link.owner(spans,pc)
                    need(member in maps['B-'+obj]['members'] and member.startswith('libsharpyuv.a('),
                         'wrong archive provenance')
        diag=inputs(e,a)
        report['architectures'][a]=dict(source=source,diagnostic=diag,locations=loc)
        for g in GRADES:
            report['groups'][a+'-'+g]=group(e,a,g,b,maps,diag,loc,decoder)
    return report

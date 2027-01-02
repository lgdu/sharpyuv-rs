# SPDX-License-Identifier: BSD-3-Clause
"""Strict review of §4.4. Inputs are sealed raw files, never another report."""
import ctypes
from pathlib import Path
import re

from spec import ARCH, ROOTS, SHARP, need, sha, digest, read, schedule
import provenance
import check
import controls


def environment(e,d,vm,a,g,lock):
    meta=read(vm/'vm.json')
    machine=read(vm/'results/machine.json')
    approved=lock['vm'][a]
    args=meta['command']
    log=(vm/'console.log').read_text()
    base=Path(args[args.index('-initrd')+1]).parent
    need(base.name==vm.name and args==[x.replace('{run}',str(base)) for x in approved['template']]
         and meta['version']==approved['version'] and 'Fault exit=0' in log and meta['status']==0
         and lock['time_ns']<meta['start_ns']<meta['end_ns'],'VM provenance')
    wanted=[args[0],args[args.index('-kernel')+1],approved['cpio']]
    boot=str(base/'boot.cpio')
    need(set(meta['files'])==set(wanted+[boot]) and len(meta['files'][boot])==64 and
         all(meta['files'][k]==lock['binaries'][k] for k in wanted),'VM tools')
    need(machine['uname'][0]=='Linux' and machine['uname'][4]==a and
         machine['boot'].strip()==args[args.index('-append')+1] and
         ('asimd' if a=='aarch64' else 'avx2') in machine['cpu'],'guest identity')
    suite={n:digest(e/'tools/fault'/n) for n in ('inject.py','guest.py','spec.py')}
    need(meta['init']==digest(e/'tools/fault/init') and machine['suite']==suite
         and machine['observer']==digest(e/'tools/d1/observe.py')
         and machine['wrapper']==digest(d/'enter') and machine['gdb']==approved['gdb']
         and machine['interpreter']==approved['interpreter'] and machine['python']==approved['python']
         and machine['build']==digest(d/'build.json') and machine['plan']==meta['plan']==digest(vm/'plan.json'),
         'collector identity')
    jobs=read(d/(g+'.json'))
    need(read(vm/'plan.json')==dict(arch=a,grade=g,root=ROOTS[g],pilot=False,jobs=jobs)
         and jobs==schedule(read(d/'build.json'),g),'execution plan')
    need(re.findall(r'^(\d{3}-\S+) \d+\s*$',log,re.M)==[j['id'] for j in jobs],'console order')
    return dict(cpu=approved['cpu'],kernel=machine['uname'][2],backend=approved['version'].splitlines()[0],
                boot=meta['files'][boot],start_ns=meta['start_ns'],end_ns=meta['end_ns'],plan=meta['plan'])


def stats(rows):
    fail=[r for r in rows if r['result']==0]
    recovery=[r for r in rows if r['id']==3 and r['mode']!='normal' and r['result']==1]
    need([r['job'] for r in recovery]==[r['job'] for r in fail],'recovery association')
    alloc=[r for r in fail if r['mode']=='allocation']
    return dict(requests=len(rows),processes=sum(r['id']==1 for r in rows),
                success=len(rows)-len(fail),expected_failure=len(fail),recovery=len(recovery),
                invalid=sum(r['mode']=='invalid' for r in fail),allocation=len(alloc),
                rust=sum(r['proof']['allocation']['rust_vector'] is not None for r in alloc),
                external=sum(r['mode']=='external' for r in fail),
                direct_zero=sum(r['error'] is None for r in fail),web_oom=sum(r['error']==1 for r in fail),
                encoded=sum(r['decoded'] is not None for r in rows))


def observed(t):
    argv=t['argv']
    if argv[1] in ('one','zero','hundred','error','cold','policy','concurrent'):
        return 'F0','cal',argv[1]
    if t['treatments']:
        return 'FI',argv[1],t['treatments'][0]['kind']
    return ('F1' if t['events'] else 'F2'),argv[1],('invalid' if argv[2]=='invalid' else 'normal')


def compare_success(row,chunk,ref):
    i=row['id']
    entry=row['entry']
    yuv=ref['convert',i][0]
    if row['result']:
        controls.compare(entry,chunk,ref[entry,i])
        if entry!='encode':
            need(chunk[0][:43]==yuv,'cross-entry YUV')
    if row['proof'] and (row['result'] or row['mode']=='external'):
        need(row['proof']['sharp_yuv']==sha(yuv),'measured YUV vs upstream')
    row['reference']=sha(ref[entry,i][0]) if row['result'] else None
    row['difference']=None


def index_entry(j,f):
    return dict(id=j['id'],mode=j['mode'],stage=j['stage'],phase=j['phase'],
                requests='1..3' if j['phase']!='F0' else read(f/'gate.json')['calls'],
                files=sorted(str(x.relative_to(f)) for x in f.rglob('*') if x.is_file()))


def review_group(e,a,g,b,lock,src,decoder,index):
    label=a+'-'+g
    vm=e/'raw'/label
    info=environment(e,e/a,vm,a,g,lock)
    stages=['A','B'] if g=='S1' else ['A','B','rollback']
    jobs=read(vm/'plan.json')['jobs']
    data=vm/'results'
    want={'machine.json',*[j['id'] for j in jobs],*[s+suffix for s in stages for suffix in ('.json','.ok','.log')]}
    need({f.name for f in data.iterdir()}==want,'job set')
    ref={}
    previous=None
    last=0
    process_ids=set()
    sessions=set()
    rows=[]
    stage_results={}
    for stage in stages:
        selected=[j for j in jobs if j['stage']==stage]
        plan=[(j['phase'],j['entry'],j['mode']) for j in selected]
        actual=[observed(read(data/j['id']/'trace.json')) for j in selected]
        coverage=controls.independent(stage,plan,actual)
        negative=controls.missing(stage,plan,actual)
        snap=read(data/(stage+'.json'))
        installed=provenance.tree(e,a,g,b,stage,snap)
        if previous is not None:
            changed={k for k in installed if installed[k]!=previous[k]}
            paths=['/upstream/client','/external/direct','/external/webp'] if g=='S1' else ['/dynamic/lib/'+SHARP]
            need(changed=={b['cwd']+s for s in paths},'swap boundary')
        previous=installed
        need(snap['ids']==[j['id'] for j in selected] and not snap['status'] and last<snap['start']
             and (data/(stage+'.log')).stat().st_size,'stage order')
        last=snap['start']
        session=set()
        gates={}
        live=None
        for j in selected:
            f=data/j['id']
            prefix=str(f.relative_to(e))
            need(prefix in index and index.pop(prefix)==index_entry(j,f),'request index')
            t=read(f/'trace.json')
            need(last<t['start']<t['finish']<snap['stop'] and (t['pid'],t['ticks']) not in process_ids
                 and t['backend']=='16.3' and t['python']==lock['vm'][a]['python']
                 and t['clock']=='CLOCK_MONOTONIC','process interval or backend')
            last=t['finish']
            session.add(t['session'])
            process_ids.add((t['pid'],t['ticks']))
            pairs,ev,owner,aux=provenance.process(e/a,g,b,j,t,installed)
            if j['phase']=='F0':
                gates[j['id']]=provenance.calibrate(f,j,t,ev,a=='aarch64')
                continue
            records,chunks=check.inspect(f,j,t,pairs,ev,owner,aux,src,decoder)
            for row,chunk in zip(records,chunks,strict=True):
                row.update(group=label,provider=j['provider'],trace=prefix+'/trace.json')
                if row['decoded']:
                    need(chunk[1]==(f/'decoded'/str(row['id'])).read_bytes(),'sealed decoded RGBA')
                if stage=='A' and j['phase']=='F1' and j['mode']=='normal':
                    ref[j['entry'],row['id']]=chunk
                rows.append(row)
            if j['entry']=='encode' and j['mode']=='allocation':
                live=t
                negative.update(controls.mutations(f,j,t,pairs,ev,owner,aux,src,decoder,chunks))
            if j['entry']=='explicit' and j['mode']=='normal' and j['phase']=='F2':
                negative['planes']=controls.planes(chunks)
                negative['F2_residue']=controls.residue(t,live)
            for row,chunk in zip(records,chunks,strict=True):
                compare_success(row,chunk,ref)
        need(len(session)==1 and not session.intersection(sessions),'debugger session reuse')
        sessions.update(session)
        last=snap['stop']
        stage_results[stage]=dict(stats=stats([r for r in rows if r['stage']==stage]),
            coverage=coverage,missing=[],extra=[],controls=negative,calibration=gates,session=next(iter(session)))
    status=['M1 provenance checked','S1 application relink' if g=='S1' else 'only SharpYUV swapped A/B/A',
            'target deployment and policy checked for this test','runtime providers verified',
            'F0 and fault calls verified','§4.4 passed, F2 uninjected controls verified','replay pending']
    return dict(environment=info,stages=stage_results,status=status,difference=None),rows


def input_triplet(src,hashes):
    images=[src[i:i+100] for i in (0,100,200)]
    need(len(src)==300 and hashes==[sha(image) for image in images]
         and len(set(hashes))==3,'input triplet')
    for image in images:
        # The sample formula yields alpha in [65,255], including one opaque pixel.
        alpha=image[3::4]
        need(min(alpha)>=65 and min(alpha)<255,'no partial alpha or invalid range')


def review(e,manifest):
    lock=read(e/'freeze.json')
    index=read(e/'index.json')
    src=(e/'trio.rgba').read_bytes()
    input_triplet(src,read(e/'inputs.json'))
    decoder=ctypes.CDLL(str(e/'decoder.so'))
    groups={}
    origins={}
    rows=[]
    for a in ARCH:
        b,origins[a]=provenance.verify(e,a)
        for g in ROOTS:
            groups[a+'-'+g],part=review_group(e,a,g,b,lock,src,decoder,index)
            rows.extend(part)
    need(not index,'surplus jobs')
    totals={k:stats([r for r in rows if r['stage'] in subset])
            for k,subset in [('primary',['A','B']),('rollback',['rollback']),('all',['A','B','rollback'])]}
    return dict(scope=lock['scope'],version=lock['version'],manifest=manifest,freeze=digest(e/'freeze.json'),
                origins=origins,groups=groups,requests=rows,totals=totals,
                calibrations=sum(len(s['calibration']) for g in groups.values() for s in g['stages'].values()))

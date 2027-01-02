# SPDX-License-Identifier: BSD-3-Clause
"""Recalculate every group from sealed process, mapping, input and output records."""
import csv
import ctypes
import json
from collections import Counter
from pathlib import Path
import struct
import audit
from archive import fetch
from events import pair,check_calls
from identity import build,source,runtime,ROOTS,SHARP,parents,installation
from negative import controls,rgba_same,reject,stamp
from observed import observed,input_checks
from planes import need,compare,split
from roster import HOSTS,decode,sha
from rules import verify_group
from screen import read,validate

def compare_payload(e,c,receipt,reference):
    left=fetch(e,reference['output'])
    right=fetch(e,receipt['output'])
    compare(c,left,right)
    need(receipt['output']==reference['output'],'payload hash or length')
    if c['output']=='WebP':
        rgba_same(fetch(e,reference['rgba']),fetch(e,receipt['rgba']))

def diagnostics(e,arch,samples):
    d=e/'diagnostic'/arch
    result={}
    for row in csv.reader((d/'stats.csv').read_text().splitlines()):
        name,platform,backend,arith,seed,w,h,pattern,layout,step,depth,out,matrix,transfer,iters,passes=row
        ref=samples[name]
        need(platform==arch and backend==('Neon' if arch=='aarch64' else 'Avx2') and arith=='Native'
             and [layout,step,depth,out,matrix,transfer]==['BGRA','4','8','8','WebP','sRGB']
             and min(int(w),int(h))>=4 and (ref['width'],ref['height'])==(int(w),int(h))
             and sha((d/(name+'.rgba')).read_bytes())==ref['rgba'] and name=='scan'+passes,
             'diagnostic identity')
        result[name]=dict(passes=int(passes),iterations=int(iters),backend=backend,
                          seed=int(seed),pattern=int(pattern),pixels=ref['rgba'],binary=sha((d/'select').read_bytes()))
    need(sorted(v['passes'] for v in result.values())==[1,2,3],'diagnostic coverage')
    return result

def machine(e,run,arch,grade,b,freeze):
    m=read((run/'results' if run.parent.name=='screen' else run)/'machine.json')
    vm=read(run/'vm.json')
    cmd=vm['command']
    need(cmd[cmd.index('-cpu')+1]==('cortex-a72' if arch=='aarch64' else 'Haswell-noTSX')
         and cmd[cmd.index('-accel')+1]=='tcg' and cmd[cmd.index('-nic')+1]=='none' and
         m['uname'][4]==arch and vm['files'][cmd[0]]==freeze['binaries'][cmd[0]],'machine')
    need(m['plan']==vm['plan']==sha((run/'jobs.json').read_bytes()) and
         m['build']==sha((e/arch/'build.json').read_bytes()),'VM plan')
    need(m['observer']==sha((e/'tools/d1/observe.py').read_bytes()) and
         m['batch']==sha((e/'tools/matrix/batch.py').read_bytes()) and
         m['wrapper']==sha((e/arch/'enter').read_bytes()) and m['gdb'] in freeze['binaries'].values(),
         'observer version')
    need('Matrix exit=0' in (run/'console.log').read_text(errors='replace'),'shutdown')
    return dict(qemu=vm['files'][cmd[0]],kernel=vm['files'][cmd[cmd.index('-kernel')+1]],
                observer=m['observer'],gdb=m['gdb'],wrapper=m['wrapper'],uname=m['uname'])

def stage_counts(formal):
    return dict(expected=len(formal),executed=len(formal),success=sum(r['exit']==0 for r in formal),
                bytes=sum(r['size'] for r in formal),
                hits=sum(r['observed'] for r in formal) if formal[0]['phase']=='F1' else None,
                webp=sum(r['output']=='WebP' for r in formal),differences=0,
                kernel=dict(sorted(Counter(r['kernel'] for r in formal if r['kernel']).items())),
                entries=dict(sorted(Counter(r['entry'] for r in formal).items())))

def calibration_guards(screen,b):
    # Apply the normal checks to the deliberately filtered short processes.
    results={}
    for job in read(screen/'jobs.json')['jobs']:
        if job.get('omit') not in ('all','convert'):
            continue
        d=screen/'results'/job['id']
        trace=read(d/'trace.json')
        expected=b['A']['sharp']['symbols']+b['shared']['libwebp.so.7.2.0']['symbols']
        need((d/'output').stat().st_size>0 and trace['exit']==0,'omission calibration process')
        if job['omit']=='all':
            reject(results,'missing-control','WebPEncode control',check_calls,
                   job['case'],trace,{'WebPEncode':[]},trace['events'],{})
        else:
            reject(results,'missing-conversion-filter','incomplete conversion coverage',pair,trace,expected,'F1')
    return results


def run_group(e,arch,grade,rows,planned,b,maps,decoder,freeze):
    label=arch+'-'+grade
    run=e/'raw'/label
    screen=e/'screen'/label
    meta=machine(e,run,arch,grade,b,freeze)
    need(machine(e,screen,arch,grade,b,freeze)==meta,'F0 platform')
    calibrated=validate(e,screen,arch,grade)
    need(calibrated==read(e/'preflight.json')['selection'][label],'calibration or A/A mismatch')
    actual_plan=read(run/'jobs.json')
    need(actual_plan=={'root':ROOTS[grade],'jobs':planned},'scheduled plan drift')
    ids=[j['id'] for j in planned]
    need(sorted(ids)==sorted(rows) and len(ids)==len(set(ids)),'stage IDs')
    results=[]
    records={}
    phases={}
    timeline=0
    pids=set()
    sessions=set()
    previous_tree=None
    comparisons=Counter()
    f1_bindings=0
    ctrl_events=0
    for stage in (['A','B'] if grade=='S1' else ['A','B','rollback']):
        for phase in ['F1','F2']:
            section=stage+'-'+phase
            snap=read(run/(section+'.json'))
            sub=[j for j in planned if j['phase']==phase and j['stage']==stage]
            need([j['id'] for j in sub]==snap['ids'] and timeline<snap['start'] and (run/(section+'.ok')).is_file(),
                 'stage order')
            timeline=snap['start']
            provider='B' if stage=='B' else 'A'
            tree=runtime(b,grade,stage,snap)
            installation(e,arch,grade,b,stage,tree)
            if previous_tree is not None:
                allowed=set()
                if phase=='F1':
                    allowed=({b[provider][k]['path'] for k in ('direct','webp')} if grade=='S1' else
                             {b[provider]['sharp']['path']})
                delta={k for k in set(tree)|set(previous_tree) if tree.get(k)!=previous_tree.get(k)}
                need(delta==allowed,'installation delta')
            previous_tree=tree
            verify_group(grade,[j['case'] for j in sub],stage=='rollback')
            current=[]
            current_session=None
            for job in sub:
                name=job['id']
                path=run/name
                t=read(path/'trace.json')
                receipt=read(path/'receipt.json')
                c=job['case']
                need(rows[name]=={k:v for k,v in c.items() if k!='hit'},'wrong data association '+label+'/'+name)
                need(t['argv']==job['argv'] and t['abi']==arch+'-linux-gnu' and t['backend']=='16.3'
                     and t['clock']=='CLOCK_MONOTONIC' and timeline<t['start']<=t['finish']<snap['stop'],
                     'process lifetime or command')
                timeline=t['finish']
                if current_session is None:
                    current_session=t['session']
                    need(current_session not in sessions,'GDB session reuse')
                    sessions.add(current_session)
                ident=(t['pid'],t['ticks'])
                need(t['session']==current_session and ident not in pids,'reused process')
                pids.add(ident)
                syms=source(t,b,arch,grade,provider,c['consumer'],tree)
                need(job['exe']==t['maps']['files'][t['exe']]['sha256'],'consumer digest')
                link=e/arch/provider/(c['consumer']+'.map') if grade=='S1' else None
                pairs,ev=pair(t,syms,phase,link)
                hits=kernel=None
                if phase=='F1':
                    client=json.loads((path/'stdout').read_bytes() or b'{}')
                    hits,kernel=check_calls(c,t,pairs,ev,client)
                    f1_bindings+=sum(op['action']=='add' for op in t['changes'])
                    ctrl_events+=int(c['entry']=='cwebp')
                raw=fetch(e,receipt['output'])
                if c['output']=='WebP':
                    decoded=decode(raw,c['width'],c['height'],decoder)
                    rgba_same(decoded,fetch(e,receipt['rgba']))
                elif c['sample']=='log100':
                    y=split(c,raw)['Y'][2]
                    point=struct.unpack_from('<H',y,2*(78*129+91))[0]
                    need(point==(3367 if arch=='x86_64' and c['config']=='log' else 3341),'Log100 value')
                i=job['index']
                if stage!='A':
                    compare_payload(e,c,receipt,records['A',phase,i])
                    comparisons['rollback' if stage=='rollback' else 'AB-'+phase]+=1
                if phase=='F2':
                    compare_payload(e,c,receipt,records[stage,'F1',i])
                    comparisons[stage+'-F1-F2']+=1
                records[stage,phase,i]=receipt
                result=dict(c,id=name,pid=t['pid'],ticks=t['ticks'],exe=job['exe'],session=t['session'],
                            trace=receipt['trace'],exit=t['exit'],observed=hits,kernel=kernel,
                            sha256=receipt['output'][0],size=receipt['output'][1],
                            rgba=receipt.get('rgba',[None])[0],events=t['event_count'])
                current.append(result)
                results.append(result)
            timeline=snap['stop']
            phases[section]=stage_counts(current)
            ready=[i for i,r in enumerate(current) if r['config']=='ready']
            if stage!='rollback' and phase=='F1':
                i,=ready
                need([x['observed'] for x in current[i-1:i+2]]==[1,0,1],'preconverted bracket')
    tests=controls(e,arch,grade,b,maps,planned)
    if grade!='S1':
        rejected=calibration_guards(screen,b)
        need(len(rejected)==2,'missing capture controls')
        tests.update(rejected)
    return dict(machine=meta,selection=calibrated,counts=phases,compared=dict(comparisons),
                function_bindings_closed=f1_bindings,cwebp_controls=ctrl_events,negative=tests,
                status=['matrix verified','outputs identical','frozen M1 consumers and P1 SDK' if (e/'p1-manifest.json').is_file() else 'scoped to frozen M1 artifacts',
                        'fault recovery outside matrix','no timing','diagnostic passes only',
                        'coverage and controls verified, replay pending']),results

def review(e,seal):
    freeze=read(e/'freeze.json')
    lock=audit.load(e)
    samples=input_checks(e,lock)
    expected,actual={},{}
    built={}
    report=dict(rule=freeze['v'],freeze=sha((e/'freeze.json').read_bytes()),roster=freeze['roster'],raw=seal,
                groups={},diagnostics={},link={},formal_passes=None,release='matrix only' if (e/'p1-manifest.json').is_file() else 'pending other M2 gates')
    decoder=ctypes.CDLL(str((e/'decoder.so').resolve()))
    need(freeze['decoder']==decoder.WebPGetDecoderVersion(),'decoder version')
    for arch in HOSTS:
        b,maps=build(e,arch)
        built[arch]=(b,maps)
        report['link'][arch]=dict(maps=maps,parents=parents(e,arch,b))
        report['diagnostics'][arch]=diagnostics(e,arch,samples)
        for grade in ['D1','D2','S1']:
            key=(arch,grade)
            expected[key]=read(e/'expected'/(arch+'-'+grade+'.json'))
            actual[key]=observed(e,arch,grade,b,samples)
    required=[j['case'] for jobs in expected.values() for j in jobs if j['case']['scope']=='formal']
    measured=[r for rows in actual.values() for r in rows.values() if r['scope']=='formal']
    report['expected']=audit.check(lock,required)
    report['actual']=audit.check(lock,measured)
    report['omissions']=audit.controls(lock,required,measured)
    need(report['expected']==read(e/'preflight.json')['coverage'],'preflight drift')
    report['tool_controls']={}
    reject(report['tool_controls'],'old-comparator','tool identity',stamp,
           (e/'tools/d1/compare.py').read_bytes(),freeze['files']['tools/matrix/planes.py'][1])
    all_rows=[]
    for arch,grade in expected:
        group,rows=run_group(e,arch,grade,actual[arch,grade],expected[arch,grade],*built[arch],decoder,freeze)
        report['groups'][arch+'-'+grade]=group
        all_rows.extend(rows)
    report['totals']={}
    for scope in ['formal','rollback']:
        report['totals'][scope]={}
        for phase in ['F1','F2']:
            subset=[r for r in all_rows if r['phase']==phase and r['scope']==scope]
            report['totals'][scope][phase]=stage_counts(subset)
    return dict(summary=report,requests=all_rows)

# SPDX-License-Identifier: BSD-3-Clause
"""Reconcile registration, effective scope, counters and teardown for each process."""
import re
import calibration
import capture
import s_link
import reader
from cases import kernels, outer, reject
from probes import definitions, INIT
from spec import ROOTS, need, read, digest


def clean(s):
    need(s['tracing']=='0' and not (s['definitions'] or s['enabled'] or s['profile']),'residual probes')


def ledger(changes,config):
    pairs = [(op,k,config[k]['id']) for op in ('register','unregister') for k in config]
    actual = [(op,k,n) for _,op,k,n in changes]
    for op,key,num in pairs:
        need(actual.count((op,key,num))==1,f'{op} {key}/{num}')
    need(len(actual)==len(pairs) and len({v['id'] for v in config.values()})==len(config),'extra binding')


def lifecycle(job,r,arch,root,obj,counts,previous):
    cfg = r['config']
    plain = job['phase']=='F2'
    defs = {} if plain else definitions(arch,root,obj['symbols'])
    times = [previous,r['before']['ns'],*[a for a,x,_,_ in r['changes'] if x=='register'],
             r['ready']['ns'],r['start'],r['process']['ns'],r['release'],r['stop'],r['stopped']['ns']]
    times += [s['ns'] for s in r.get('denied',{}).values()]
    times += [a for a,x,_,_ in r['changes'] if x=='unregister']+[r['after']['ns']]
    need(times==sorted(times) and r['start']<r['release']<r['stop'],'observer interval')
    states = [r[k] for k in ('before','ready','stopped','after')]
    for state in states:
        need(not state['pids'] and state['tracer']=='nop' and '[mono]' in state['clock'],'observer scope')
    clean(r['before'])
    clean(r['after'])
    ledger(r['changes'],cfg)
    need(set(cfg)==set(defs) and set(counts)<=set(defs),'probe inventory')
    if plain:
        clean(r['ready'])
        clean(r['stopped'])
        need(not r['changes'] and not r.get('disabled') and not counts,'observed F2')
        return {}
    normalized = {re.sub(r':0x([0-9a-f]+)',lambda m:':0x'+format(int(m[1],16),'016x'),s)
                  for s in defs.values()}
    for k,s in cfg.items():
        need(s['enabled']=='1' and s['filter']=='none' and s['format'].startswith(f"name: {k}\nID: {s['id']}\n")
             and r['disabled'][k]==dict(s,enabled='0'),'probe state '+k)
    for which in ('ready','stopped'):
        s = r[which]
        need(s['tracing']=='1' and set(s['definitions'].splitlines())==normalized and
             sorted(s['enabled'].splitlines())==sorted('grid:'+k for k in cfg),'effective probes')
        hits = {}
        for line in s['profile'].splitlines():
            path,key,num = line.split()
            need(path==root+obj['path'] and key not in hits,'profile target')
            hits[key] = int(num)
        need(hits=={k:(counts[k] if which=='stopped' else 0) for k in cfg},'backend count')
    controls = {}
    if job['residue']:
        for phase in ('F2','F3'):
            s = r['denied'][phase]
            need(s['tracing']=='0' and s['enabled']==r['ready']['enabled']
                 and s['definitions']==r['ready']['definitions'],'residual control not triggered')
            controls[phase] = reject(clean,'residual probes',s)
        last = r['changes'][-1]
        why = f'unregister {last[2]}/{last[3]}'
        controls['unaccounted'] = reject(ledger,why,r['changes'][:-1],cfg)
    return controls


def calibration_run(f,j,arch,events,counts):
    mode = j['mode']
    if mode=='known':
        result = reader.known(f,events)
    else:
        arm = arch=='aarch64'
        args = mode,(f/'stdout').read_bytes(),(f/'planes').read_bytes(),events,arm
        result = calibration.validate(*args)
        result['controls'] = calibration.negatives(*args)
        if mode=='policy' and j['provider']=='A':
            need('false-restore' in result['controls'],'internal preservation')
        calls = [v for v in outer(events) if v['fn'] in reader.BOTH]
        if mode=='concurrent':
            records,_,_ = calibration.caller(mode,args[1],arm)
            ids = [v['id'] for v in records if 'result' in v]
            need(ids!=sorted(ids) and any(v['seq']<w['seq']<v['end'] for v in calls for w in calls),
                 'concurrent completion order and overlap')
        for v,policy in zip(calls,calibration.policies(mode,arm),strict=True):
            kernels(events,v,capture.expected_kernel(arm,j['provider']=='B',policy,True))
    return dict(event_counts=counts,result=result)


def audit(f,j,arch,grade,r,obj,ranges,previous,pilot=False):
    src = None
    if grade=='S1':
        def src(va):
            file = s_link.owner(ranges[j['provider'],j['who']],va)
            need(file.startswith('libsharpyuv.a(') or file==j['who']+'.o','static caller')
            return file
    events,counts,bias = reader.parse((f/'trace').read_text(),r,obj,ROOTS[grade],src)
    guards = lifecycle(j,r,arch,ROOTS[grade],obj,counts,previous)
    expected = {'stdout','stderr','trace'}|({'planes'} if j['who']=='client' else {'arguments','events','inputs'})
    need(set(r['files'])==expected and all(r['files'][k]==[(f/k).stat().st_size,digest(f/k)] for k in expected),
         'process inventory')
    expected.update(['tree.json','process.json'])
    if j['phase']=='F0' and not pilot:
        expected.add('gate.json')
    need({v.name for v in f.iterdir()}==expected,'extra process records')
    need(r['id']==j['id']==f.name and r['exit']==int(j['mode']=='reject') and
         (f/'stderr').read_text()==('C client: SharpYuvConvertWithOptions\n' if j['mode']=='reject' else ''),
         'exit status or diagnostic')
    if events and j['mode']!='concurrent':
        need({e['tid'] for e in events}=={r['process']['pid']},'caller PID')
    result = dict(events=len(events),counts=counts,bias=bias,guards=guards,binding=r['binding'],exe=j['exe'],
                  pid=r['process']['pid'],ticks=r['process']['ticks'],exit=r['exit'],phase=j['phase'],
                  sha256=digest(f/'stdout'),removed=len(r['config']),stage=j['stage'],client=j['who'])
    if j['phase']=='F0':
        gate = calibration_run(f,j,arch,events,counts)
        if not pilot:
            need(read(f/'gate.json')==gate,'F0 live/replay')
        result['calibration'] = gate['result']
    if j['mode']=='policy':
        result['policy'] = [{k:v[k] for k in ('seq','origin','caller','init','args')}
                            for v in events if v['fn']==INIT and v['kind']=='enter']
    return events,result

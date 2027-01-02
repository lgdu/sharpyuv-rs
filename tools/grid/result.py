# SPDX-License-Identifier: BSD-3-Clause
"""No live tools: rebuild every verdict solely from the sealed files."""
from collections import Counter
from pathlib import Path

import cases
import identity
import observed
from spec import CLIENTS, MACHINES, ROOTS, digest, need, read, schedule
from probes import CONVERT,OPTIONS


def coverage(keys,grade):
    stages = ['A','B']+(['rollback'] if grade!='S1' else [])
    wanted = [(stage,phase,client) for stage in stages for phase in ('F1','F2')
              for client in ('assertions','ndebug')]
    wanted.extend([('baseline','F2',client) for client in CLIENTS])
    delta = Counter(wanted)
    delta.subtract(keys)
    for key,n in sorted(delta.items()):
        need(n==0,('missing ' if n>0 else 'extra ')+'/'.join(key))


def environment(e,d,vm,arch,grade,lock):
    meta = read(vm/'vm.json')
    machine = read(vm/'results/machine.json')
    args = meta['command']
    need(meta['status']==0 and meta['start_ns']>=lock['time_ns'] and meta['start_ns']<meta['end_ns']
         and 'Grid exit=0' in (vm/'console.log').read_text() and
         args[args.index('-cpu')+1]==MACHINES[arch][0] and args[args.index('-nic')+1]=='none'
         and args[args.index('-accel')+1]=='tcg' and meta['version']==lock['vm'][arch]['version'],'VM run')
    need(meta['init']==digest(e/'tools/grid/init') and machine['uname'][4]==arch
         and '6.12.117' in machine['uname'][2] and 'GridVM=1' in machine['cmdline']
         and ('asimd' if arch=='aarch64' else 'avx2') in machine['cpu']
         and {'nooverwrite','record-tgid'}<=set(machine['options'].splitlines())
         and machine['interpreter']==lock['vm'][arch]['interpreter'],'guest configuration')
    for f,sha in meta['files'].items():
        if not f.endswith('/boot.cpio'):
            need(lock['binaries'][f]==sha,'VM executable')
    need(machine['build']==digest(d/'build.json') and
         machine['plan']==meta['plan']==digest(vm/'plan.json'),'guest plan')
    need(machine['suite']=={k:digest(d/k if k=='4x2.rgba' else
         e/'tools'/('d1' if k=='calibration.py' else 'grid')/k)
         for k in ['4x2.rgba','reader.py','guest.py','probes.py','spec.py','calibration.py']},'guest tools')
    return machine['uname']


def combinations(arch,grade,e,lock,roster,build,ranges,reference):
    label = arch+'-'+grade
    d,vm = e/arch,e/'raw'/label
    b = build
    jobs = schedule(grade,b)
    need(read(vm/'plan.json')==dict(arch=arch,grade=grade,jobs=jobs,pilot=False),'run list')
    uname = environment(e,d,vm,arch,grade,lock)
    env = read(d/'parents/deployment.json')['env']
    inventory = {p:identity.installation(d,b,p,grade) for p in ('A','B')}
    need(set(x.name for x in (vm/'results').iterdir())=={'machine.json',*(j['id'] for j in jobs)},
         'missing/extra jobs '+label)
    planned = [(j['stage'],j['phase'],j['who']) for j in jobs if j['mode']=='grid']
    coverage(planned,grade)
    runs,grids,faults,control,sources = {},{},{},{},{}
    previous,tree,provider = 0,None,None
    for j in jobs:
        uid,stage,phase,who,p = (j[k] for k in ('id','stage','phase','who','provider'))
        folder = vm/'results'/uid
        record = read(folder/'process.json')
        obj,actual = identity.process(folder,j,record,grade,b,inventory[p],env)
        if tree is not None:
            changed = {k for k in tree if actual[k]!=tree[k]}
            allowed = ({b[p][name]['path'] for name in (*CLIENTS,'client')} if grade=='S1'
                       else {b[p]['sharp']['path']})
            need(changed==(allowed if p!=provider else set()),'provider change '+uid)
            for k in changed:
                need(actual[k]['inode']!=tree[k]['inode'],'stale file object')
        tree,provider = actual,p
        events,row = observed.audit(folder,j,arch,grade,record,obj,ranges,previous)
        previous = record['after']['ns']
        runs[uid] = row
        if who=='client':
            continue
        counts,requests,logs,data = cases.inspect(folder,j,arch,events,roster)
        if phase=='negative':
            faults[stage,who,j['mode']]=(logs,data)
        if j['mode']!='grid':
            continue
        key = stage,phase,who
        need(key not in grids,'duplicate combination')
        grids[key]=(uid,logs,data,digest(folder/'inputs'))
        sources[key]=record['binding']
        row.update(counts_by_entry=counts,requests=requests,inputs=grids[key][-1],missing=[],duplicates=[],
                   first_difference=None)
        if phase=='F1' and stage in ('A','B'):
            control[uid] = cases.faults((logs,data),faults[stage,who,'skip'],faults[stage,who,'reject'],roster)
    coverage(list(grids),grade)
    comparisons = []
    def equal(left,right):
        key,events,data,rgb = grids[left]
        other,events2,data2,rgb2 = grids[right]
        need(events==events2 and rgb==rgb2,'caller or input difference '+key+'/'+other)
        cases.compare(data,data2,roster)
        comparisons.append([key,other])
    for who in CLIENTS:
        equal(('baseline','F2',who),('A','F2',who))
        for phase in ('F1','F2'):
            a = ('A',phase,who)
            bk = ('B',phase,who)
            equal(a,bk)
            if grade!='S1':
                back = ('rollback',phase,who)
                equal(a,back)
                control['stale-rollback-'+phase+who] = cases.reject(identity.bound,
                    'wrong provider or stale binding',sources[a],sources[back])
            control['wrong-provider-'+phase+who] = cases.reject(identity.bound,
                'wrong provider or stale binding',sources[a],sources[bk])
    for key,(uid,events,data,rgb) in grids.items():
        stage,phase,who = key
        ref = reference.setdefault(arch,(data,rgb))
        need(ref[1]==rgb,'different input across paths')
        cases.compare(ref[0],data,roster)
        if phase=='F1':
            equal(key,(stage,'F2',who))
        if who=='assertions':
            equal(key,(stage,phase,'ndebug'))
    for k,keys in [('planned',planned),('actual',list(grids))]:
        missing = ('B','F2','ndebug')
        control['omitted-'+k]=cases.reject(coverage,'missing B/F2/ndebug',[v for v in keys if v!=missing],grade)
    return dict(uname=uname,consumer='direct C',controls=control,runs=runs,comparisons=comparisons,
                status=['M1 input chain verified','consumer fixed','direct C ABI and installation verified',
                        'origin verified','grid verified','grid outputs and controls verified','replay pending'],
                expected_grids=len(planned),actual_grids=len(grids))


def review(e,manifest):
    lock = read(e/'freeze.json')
    roster = read(e/'cases.json')
    expected = cases.catalog(roster)
    groups,proof,refs = {},{},{}
    need({d.name for d in (e/'raw').iterdir()}=={a+'-'+g for a in MACHINES for g in ROOTS},'VM set')
    for arch in MACHINES:
        d = e/arch
        b = read(d/'build.json')
        proof[arch],ranges = identity.verify_build(d,b)
        for grade in ROOTS:
            label = arch+'-'+grade
            groups[label] = combinations(arch,grade,e,lock,roster,b,ranges,refs)
    totals = {}
    for group in groups.values():
        for row in group['runs'].values():
            if 'requests' not in row:
                continue
            key = ('main' if row['stage'] in ('A','B') else row['stage'])+'-'+row['phase']
            total = totals.setdefault(key,Counter())
            total['grids']+=1
            for fn,count in row['counts_by_entry'].items():
                total[fn]+=count['started']
                for k,v in count.items():
                    if v is not None:
                        total[k]+=v
    return dict(scope='M2 v0.7 section 4.1.2 direct C grid only',freeze=digest(e/'freeze.json'),
                version=lock['version'],manifest=manifest,roster=roster,expected=expected,
                columns=['request','entry','call','return','written','rgb','block','Y','U','V','probe'],
                probe_columns=['entry_event','return_event','return','delegated','kernel','hits','preserves'],
                groups=groups,totals=totals,origins=proof,release='not assessed')

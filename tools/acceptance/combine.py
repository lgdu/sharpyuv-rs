# SPDX-License-Identifier: BSD-3-Clause
"""Consume only the fresh per-request reconstructions. A failure aborts sign-off."""
from collections import Counter
import json
from pathlib import Path
from sequence import assess,sha,read,digest,need,reject,WEB,SHARP
import cpureview
from planes import compare

ARCHES=('x86_64','aarch64')
GRADES=('D1','D2','S1')
KEYS={a+'-'+g for a in ARCHES for g in GRADES}


def roster(keys):
    need(Counter(list(keys))==Counter(KEYS),'combination inventory')


def shared(expected,observed):
    for key,value in expected.items():
        need(observed.get(key)==value,'inconsistent '+key)


def provenance(e,work,a,index,o,matrix,grid,fault,deployment):
    d1=read(work/(a+'-d1/report.json'))
    s=read(work/(a+'-s1/recomputed.json'))
    parent=index['parents'][a]
    d=e/a
    b=read(d/'build.json')
    need(b['arch']==a and b['parent']==parent['static'] and b['d1']==o['parent']==parent['d1'],'M1 seals')
    common=dict(archive=parent['static'],dynamic=parent['d1'],
                **{k:o[k] for k in ('build_id','sdk','cwebp','libwebp','shared')})
    shared(common,matrix['summary']['link'][a]['parents'])
    shared(dict(common,commit=o['commit'],tree=o['tree']),fault['origins'][a])
    shared(dict(d1=o['parent'],m1=b['parent'],**{k:o[k] for k in ('commit','tree','target','sdk')}),
           grid['origins'][a])
    shared(dict(archive=o['sdk'],build_id=o['build_id'],original=o['A'],candidate=o['B']),d1['selection'])
    need(d1['commit']==s['candidate']==o['commit'] and d1['consumers']['webp']==o['shared']==
         b['shared'][WEB]['sha256'] and d1['consumers']['cwebp']==b['shared']['cwebp']['sha256']==o['cwebp']
         and o['upstream_files']==367 and len(o['symbols'])==7 and o['target']==a+'-unknown-linux-gnu'
         and o['B']==o['raw']['libsharpyuv_c.so'],'D1 evidence')
    need(s['application']=='S1' and s['S2']=='not needed' and s['libwebp']==b['webp_archive']==o['libwebp']
         and s['sdk']==o['sdk'] and s['build_id']==o['build_id'] and len(s['controls'])==10
         and s['counts']==dict(F0=20,F1=42,F2=42),'S1 grade')
    for p in ['A','B']:
        need(b[p]['sharp']['sha256']==o[p]==digest(d/p/SHARP) and
             s['archives'][p]==b[p]['archive']==o['archives']['static' if p=='A' else 'candidate/sdk'],
             'library input '+p)
    need(o['raw']['libsharpyuv_c.a']==s['archives']['B'] and
         len(d1['primary'])==6 and len({q['output'] for q in d1['primary']})==1 and
         len([q for q in d1['requests'] if q['id'].endswith('F1-version')])==3,'D1 rollback or attribution')
    need(all(k in o['controls'] for k in [SHARP,'libsharpyuv.a','sharpyuv_c','sharpyuv']),'origin controls')
    models=['cortex-a72'] if a=='aarch64' else ['Haswell-noTSX','IvyBridge']
    machines={}
    for model in models:
        g=deployment[model]
        need(g['selection']==d1['selection'] and g['parent']==digest(work/(a+'-d1/report.json'))
             and g['counts']==dict(F0=37,F1=21,F2=21) and len(g['primary'])==6
             and g['runtime']['glibc']=='glibc 2.41' and g['isolation']==dict(coexist='private Rust selected',
               fallback='system upstream rejected',missing='loader exit 127',wrong='same-name upstream rejected'),
             'D2 deployment '+model)
        machines[model]=dict(kernel=g['runtime']['kernel'],glibc=g['runtime']['glibc'],
            added=g['additional_mappings'],prefix=g['prefix'],tests=g['checks'],negative=g['isolation'],
            probes=g['counts'],dispatch=[q.get('kernels') for q in g['primary'] if q.get('kernels')])
    return dict(machines=machines,static=dict(direct=s['direct_C'],grade=s['application'],S2=s['S2'],
            controls=s['controls'],archives=s['archives'],systems=s['mappings']),d1=dict(
            added=d1['additional_mappings'],consumers=d1['consumers'],primary=d1['primary']),
            keys=common,controls=dict(bad_build_id=reject('inconsistent build_id',shared,common,
            dict(common,build_id='stale')),bad_tree=reject('inconsistent tree',shared,dict(tree=o['tree']),
            grid['origins'][next(x for x in ARCHES if x!=a)])))


def matrix_checks(m,a,g):
    label=a+'-'+g
    s=m['summary']
    dynamic=g!='S1'
    h=s['groups'][label]
    pre=h['selection']
    cwebp=185 if dynamic else 0
    size,hits,photo=(304,282,[104,52]) if dynamic else (214,201,[78,26])
    need(pre['stable']==(33 if dynamic else 28) and set(pre['differences'])=={
        '33x33','alpha','copy','hidden','large','matrix','point','redblue','stripes','wrong'}
        and pre['differences']['point']==([3367,3341] if a=='x86_64' else [3341,3341]),'discriminating samples')
    controls=pre['controls']
    negative={v for x in controls.values() if isinstance(x.get('rejected'),list) for v in x['rejected']}
    need(negative>={'deleted-return','false-restore','duplicate-entry','truncation','swapped-request',
                    'corrupt-matrix','corrupt-args'} and any(x.get('denied')==['F2','F3'] for x in controls.values()),
         'F0 sensitivity')
    needed={'missing-WebP-mapping','missing-control','missing-conversion-filter',
            'false-5x5-cwebp-noasm'} if dynamic else {'missing-WebP-member'}
    needed.update({'A-at-B-path','unclosed-binding','stale-offset','writer-swap','wrong-consumer',
        'wrong-matrix-result','wrong-kernel','duplicated-id','false-4x2-convert-main','false-4x2-encode-main',
        'dropped-return','truncated-plane','empty-bitstream','false-5x5-encode-off','false-5x5-encode-ready'})
    needed.update('changed-'+k for k in ['RGBA','U','Y','V','alpha','padding','bitstream'])
    need(needed<=h['negative'].keys() and h['cwebp_controls']==cwebp and h['function_bindings_closed']>0,
         'matrix controls')
    rows=[x for x in m['requests'] if x['arch']==a and x['grade']==g]
    need(len({r['id'] for r in rows})==len(rows)==4*size+36*dynamic,'matrix run IDs')
    entries=dict(convert=62,options=8,encode=89,explicit=53,rgb=1,rgba=1)
    if dynamic:
        entries['cwebp']=90
    for key,count in h['counts'].items():
        stage,phase=key.split('-')
        back=stage=='rollback'
        subset=[r for r in rows if r['phase']==phase and (r['scope']=='rollback')==back and
                r['provider']==('A' if back else stage)]
        n=18 if back else size
        need(len(subset)==count['expected']==count['executed']==count['success']==n
             and not count['differences'] and all(r['size']>0 and not r['exit'] and
             r['observed']==(r['hit'] if phase=='F1' else None) for r in subset),'matrix group '+key)
        if not back:
            identity='/'.join([a,subset[0]['environment'],g,stage,phase])
            need(s['expected']['groups'][identity]==photo==s['actual']['groups'][identity] and
                 count['entries']==entries and count['hits']==(hits if phase=='F1' else None),'entry counts')
        if phase=='F1' and not back:
            for w,height in [(1,1),(4,2),(3,17),(17,3),(4,4),(5,5)]:
                for entry in ['convert','options','explicit','encode']+(['cwebp'] if dynamic else []):
                    samples=[r for r in subset if r['entry']==entry and r['config']=='main' and
                             r['width']==w and r['height']==height]
                    wanted=int(entry in ('convert','options') or min(w,height)>=4)
                    need(samples and all(r['observed']==wanted for r in samples),'small '+entry+' '+str((w,height)))
    compared={k:size for k in ['A-F1-F2','AB-F1','AB-F2','B-F1-F2']}
    if dynamic:
        compared.update({'rollback':36,'rollback-F1-F2':18})
    need(h['compared']==compared,'cross-phase comparisons')
    return dict(expected=4*size,actual=len(rows)-36*dynamic,rollback=36*dynamic,
        hits=hits*2,bypasses=2*(size-hits),photo_per_provider_phase=photo,by_stage=h['counts'],
        cwebp_controls=cwebp,bindings=h['function_bindings_closed'],stable=pre['stable'],
        contrasts=pre['differences'],compared=compared,negative=h['negative'],F0=controls)


def grid_checks(h,dynamic):
    runs={k:r for k,r in h['runs'].items() if k.endswith('-grid')}
    expected={(p,phase,mode) for p in ['baseline','A','B']+(['rollback'] if dynamic else [])
              for phase in (['F2'] if p=='baseline' else ['F1','F2']) for mode in ['assertions','ndebug']}
    need(len(expected)==len(runs)==h['expected_grids']==h['actual_grids'] and
         len({r['sha256'] for r in runs.values()})==1,'grid count or outputs')
    for k,r in runs.items():
        expected.remove((r['stage'],r['phase'],r['client']))
        traced=r['phase']=='F1'
        need(not r['exit'] and r['first_difference'] is None and not r['missing'] and not r['duplicates']
             and len(r['requests'])==1152 and all(v[0]==i and v[2:4]==[1,1] and v[4]>0 and
             bool(v[-1])==traced for i,v in enumerate(r['requests'],1)),'grid per case '+k)
        for entry,n in [('SharpYuvConvert',72),('SharpYuvConvertWithOptions',1080)]:
            vals=r['counts_by_entry'][entry]
            need(all(vals[x]==n for x in ['started','returned','successful','outputs'])
                 and vals['observed']==(n if traced else None),'grid entry')
        if traced and r['stage']!='rollback':
            need({'duplicate','skip','stale','matrix','truncated','Y','U','V','padding'}<=h['controls'][k].keys(),
                 'grid negatives')
    need(not expected and {'omitted-actual','omitted-planned'}<=h['controls'].keys(),'grid inventory')
    return dict(expected=8*1152,actual=sum(len(v['requests']) for v in runs.values() if v['stage'] in ['A','B']),
                rollback=4608*dynamic,baseline=2304,observed_F1=4608,negative=h['controls'],
                runs={k:{f:v[f] for f in ['counts_by_entry','sha256','exe','pid','ticks']} for k,v in runs.items()})


def fault_checks(f,label,dynamic):
    h=f['groups'][label]
    stages=['A','B']+(['rollback'] if dynamic else [])
    need(set(stages)==h['stages'].keys() and not h['difference'],'fault stages')
    summary={}
    for name in stages:
        stage=h['stages'][name]
        stats=stage['stats']
        rows=[x for x in f['requests'] if x['group']==label and x['stage']==name]
        failures=[x for x in rows if not x['result']]
        need(not stage['missing'] and not stage['extra'] and len(rows)==stats['requests']==54
             and stats['expected_failure']==len(failures)==stats['recovery']==10 and
             stats['rust']==4*(name=='B') and stats['direct_zero']==6 and stats['web_oom']==4,'fault coverage')
        for bad in failures:
            seq=sorted([x for x in rows if x['job']==bad['job']],key=lambda x:x['id'])
            need([x['result'] for x in seq]==[1,0,1] and len({(x['pid'],x['ticks']) for x in seq})==1
                 and bad['error']==(None if bad['entry'] in ('convert','options') else 1) and
                 all(not x['difference'] for x in seq),'error and recovery '+bad['job'])
        controls=stage['controls']
        need({'fresh_pid','wrong_code','failed_recovery','fallback','malloc_nonnull','lost_event','missing_fault',
             'zero_success','stale_recovery','F2_residue','duplicate'}<=controls.keys(),'fault controls')
        for k,c in controls.items():
            if k!='common_key':
                for v in (c.values() if k=='planes' else [c]):
                    need(v['expected']==v['observed'],'fault rejection '+k)
        summary[name]=dict(counts=stats,negative=controls)
    return dict(expected=108,actual=sum(summary[n]['counts']['requests'] for n in ['A','B']),rollback=54*dynamic,
                failures=20,recovered=20,rust=4,stages=summary)


def reconcile(changes):
    active={}
    for c in changes:
        i=c['bp']
        if c['action']=='add':
            need(i not in active,'duplicate binding '+str(i))
            active[i]=c['addr']
        else:
            need(c['action']=='delete' and active.pop(i,None)==c['addr'],'unknown deletion '+str(i))
    need(not active,'unreleased binding '+','.join(map(str,sorted(active))))


def series_checks(e,a,g,index):
    import events
    from spec import bindings
    label=a+'-'+g
    vm=e/'raw'/label
    jobs=read(vm/'plan.json')['jobs']
    b=read(e/a/'build.json')
    parent=read(e/'parents'/a/'d1.json')
    need(all(parent['dynamic'][k][1]==v for k,v in b['headers'].items()),'headers')
    series=assess(e,a,g,vm)
    total=0
    for j in jobs:
        f=vm/'results'/j['id']
        rec=index[label+'/'+j['id']]
        need(rec['trace']==digest(f/'trace.json') and rec['root']==str(f.relative_to(e)) and
             rec['phase']==j['phase'] and rec['request']==j['id'],'sequence index')
        t=read(f/'trace.json')
        reconcile(t['changes'])
        if j['who']=='client':
            continue
        records=series['observed'][j['id']]['records']
        need(rec['outputs']=={str(i['id']):[i['webp'],i['rgba']] for i in records} and
             {u.name for u in (f/'decoded').iterdir()}==set(rec['outputs']),'decoded file set')
        if j['phase']=='F1':
            total+=sum(i['actual'] for i in records)
        if j['phase']=='F2':
            need(not t['changes'] and all(i['actual'] is None for i in records),'unobserved phase')
        if j['phase']=='F1' and j['stage']=='B':
            bp,=[c['bp'] for c in t['changes'] if c.get('fn')=='WebPEncode' and c.get('kind')=='entry']
            deletion,=[c for c in t['changes'] if c['bp']==bp and c['action']=='delete']
            changed=[c for c in t['changes'] if c is not deletion]
            series['exit_control']=dict(job=j['id'],deleted=deletion,why=reject('unreleased binding '+str(bp),
                                          reconcile,changed))
            last=t['events'][-1]
            need(last['kind']=='return' and last['fn']=='WebPEncode','delete event witness')
            damaged=dict(t,events=t['events'][:-1],event_count=t['event_count']-1)
            link=e/a/'B/webp.map' if g=='S1' else None
            series['lost_event']=dict(job=j['id'],ns=last['ns'],tid=last['tid'],why=reject('missing return',
                      events.pair,damaged,bindings(b,g,j)[0],'F1',link))
    need(total==18 and len(jobs)==18,'sequence hit count')
    return series


def tool_controls(e,rules):
    def approve(raw):
        need(sha(raw)==rules['files']['tools/matrix/planes.py'][1],'comparator identity')
    approved=(e/'tools/matrix/planes.py').read_bytes()
    old=(e/'legacy/compare.py').read_bytes()
    approve(approved)
    result={'old_comparator':dict(current=sha(approved),old=sha(old),why=reject('comparator identity',approve,old))}
    files=e/'cpu/IvyBridge/results/A-fault-c-valid/files'
    one,two=[(files/(str(i)+'.bin')).read_bytes() for i in [1,2]]
    spec=dict(width=5,height=5,params=dict(depth=8),consumer='explicit',output='YUV')
    compare(spec,one,one)
    swapped=two[:25]+one[25:]
    i=next(i for i in range(25) if one[i]!=swapped[i])
    why='Y '+str([i%5,i//5])
    result['whole_Y']=dict(source=sha(two),original=sha(one),substituted=sha(swapped),
                           why=reject(why,compare,spec,one,swapped))
    ids=list(rules['groups'])
    roster(ids)
    result['duplicated_group']=reject('combination inventory',roster,ids+[ids[0]])
    result['joint_omission']={k:reject('combination inventory',roster,ids[1:]) for k in ['expected','observed']}
    return result


def canonical(fresh):
    keys=sorted([p for p in fresh.glob('*/*.json') if p.name in ('report.json','recomputed.json')])
    need(len(keys)==10,'component reports')
    return {str(p.relative_to(fresh)):digest(p) for p in [*keys,fresh/'index.json']}


def review(e,work):
    def load(component):
        return read(work/component/'report.json')
    rules=read(e/'rules.json')
    index=read(work/'index.json')
    mat=load('matrix')
    grid=load('grid')
    fault=load('fault')
    orig=load('origin')
    guests=read(work/'d2/recomputed.json')['guests']
    for family in [mat['summary'],grid,fault]:
        roster(family['groups'])
    summary=mat['summary']
    need(not summary['expected']['issues'] and summary['expected']==summary['actual'] and
         len(summary['actual']['groups'])==24 and summary['formal_passes'] is None,'coverage')
    omissions=summary['omissions']
    for k in ['common-deletion','same-name-other-pixels']:
        need(omissions['actual-'+k]==omissions['expected-'+k] and 'gallery5' in str(omissions['actual-'+k]),
             'hidden omission '+k)
    need(summary['tool_controls']['old-comparator']=='tool identity','comparison tool control')
    cpu=cpureview.review(e,index,load('cpu')['machines'],grid['groups']['x86_64-S1'])
    extra=read(e/'index.json')
    need(len(extra)==108 and index['trio']==digest(e/'trio.rgba'),'sequence reference')
    controls=tool_controls(e,rules)
    sources={}
    groups={}
    sequence={}
    for a in ARCHES:
        sources[a]=provenance(e,work,a,index,orig[a],mat,grid,fault,guests)
        for g in GRADES:
            label=a+'-'+g
            dynamic=g!='S1'
            source=sources[a]
            m=matrix_checks(mat,a,g)
            c=grid_checks(grid['groups'][label],dynamic)
            f=fault_checks(fault,label,dynamic)
            sequence[label]=s=series_checks(e,a,g,extra)
            for section in [m,c,f]:
                need(section['expected']==section['actual'],'incomplete '+label)
            need(s['binary']['A']==s['binary']['B'] if dynamic else s['links'] and s['binary']['A']!=s['binary']['B'],
                 'consumer identity')
            evidence=[
                dict(official=orig[a]['official'],files=orig[a]['upstream_files'],inventory=orig[a]['upstream_tree']),
                dict(original=source['d1']['consumers'] if dynamic else source['static']['archives'],
                     sdk=orig[a]['sdk'],webp=source['keys']['shared' if dynamic else 'libwebp'],
                     direct='independent',series=s['binary'],rollback=dynamic),
                dict(symbols=orig[a]['symbols'],layout={'options':[16,8],'matrix':[48,4],'space':[16,4]},
                     cpu=list(source['machines']),target=orig[a]['target'],clean=g=='D2',point=m['contrasts']['point'],
                     dispatch=m['by_stage']['B-F1']['kernel'],sdk_smoke=orig[a]['developer']),
                dict(build_id=orig[a]['build_id'],commit=orig[a]['commit'],tree=orig[a]['tree'],
                     candidate=orig[a]['B'] if dynamic else source['static']['archives']['B'],
                     phase_control=s['wrong_phase'],sources=source['keys']),
                dict(grid_calls=c['observed_F1'],matrix_hits=m['hits'],bypasses=m['bypasses'],
                     cwebp=m['cwebp_controls'] if dynamic else None,series_hits=12),
                dict(first_difference=None,failures=f['failures'],recovered=f['recovered'],rust=f['rust'],
                     comparisons=m['compared'],F2='unobserved, output and identity checked'),
                dict(controls='checked',AA=m['stable'],missing=[],extra=[],duplicates=[],
                     replay='pending',binding=s['exit_control'],lost=s['lost_event'])]
            groups[label]=dict(grade=g,checks=[dict(item=i,status='pass' if i<7 else 'pending',evidence=v)
                    for i,v in enumerate(evidence,1)],matrix=m,grid=c,fault=f)
    roster(groups)
    return dict(schema=rules['version'],rules=digest(e/'rules.json'),manifest=digest(e/'manifest.json'),
                components=canonical(work),groups=groups,sources=sources,origins=orig,cpu=cpu,
                sequences=sequence,controls=controls,omissions=omissions,parents=rules['parents'],
                F3=None,formal_scans=None,release=None,replay='pending')

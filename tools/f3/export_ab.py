# SPDX-License-Identifier: BSD-3-Clause
"""Only read the first pass after all independent computations are complete."""
from collections import Counter,defaultdict
import csv
from fractions import Fraction
from pathlib import Path
from statistics import median
import sys

here=Path(__file__).resolve().parent
root=here.parent
sys.path.insert(0,str(root/'evidence/f3'))
sys.path.insert(0,str(here))
from prepare_ab import read,sha,put,chain,need,BLOCKS,LOCK
from controls_ab import exercise

SAMPLES=('scan1','scan2','scan3','kodim01')
PRIMARY='serial/kodim01/warm'


def write_csv(dst,name,rows):
    with (dst/(name+'.csv')).open('x',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator='\n')
        w.writeheader()
        w.writerows(rows)


def compare(first,again):
    need(first==again,'replay mismatch')


def relative(v):
    return round((v-1)*100,6)


def side_stats(prefix,stats):
    ns=stats['ns']
    return {prefix+'_'+k:v for k,v in dict(requests=stats['requests'],total_ns=stats['total_ns'],
        requests_per_s=round(stats['throughput'],6),bytes=stats['bytes'],rss_kib=stats['peak_rss_kib'],
        n=ns['n'],median_ns=ns['median'],min_ns=ns['low'],max_ns=ns['high']).items()}


def emit_requests(tables,label,block,g):
    for run in g['timed']:
        mode=run['id'].split('-')[-1]
        identity=dict(group=label,block=block,run=run['id'],provider=run['provider'],pid=run['pid'])
        refs=run['references']
        need(run['calls'] is run['passes'] is run['iterations'] is None and not run['bindings'],'timing scope')
        tables['processes'].append(dict(**identity,ticks=run['ticks'],session=run['session'],
            F1=refs[0],F2=refs[1],first_kernel_F1=g['functions'][refs[0]]['kernel'],
            before=run['before'],launch=run['launch'],start=run['start'],end=run['end'],
            finish=run['finish'],after=run['after'],bindings=run['bindings'],exit=run['status'],
            bytes=run['bytes'],rss_kib=run['rss_kib'],nvcsw=run['nvcsw'],nivcsw=run['nivcsw'],
            timer_sha256=run['audit'],maps_sha256=run['maps'],output_sha256=run['output']))
        rows=run['rows'] or [dict(sample=SAMPLES.index(mode),lane=0,i=0,warm=0,tid=run['pid'],
                            start=run['start'],end=run['end'],size=run['bytes'],result=1)]
        for r in rows:
            tables['requests'].append(dict(**identity,index=r['i'],tid=r['tid'],lane=r['lane'],
                sample=SAMPLES[r['sample']],warm=r['warm'],success=r['result'],start=r['start'],end=r['end'],
                elapsed_ns=r['end']-r['start'],bytes=r['size']))
    for uid,info in g['functions'].items():
        tables['functions'].append(dict(group=label,block=block,id=uid,pid=info['pid'],ticks=info['ticks'],
            requests=info['requests'],calls=info['calls'],kernel=info['kernel'],image=info['program'],
            trace_sha256=info['trace'],output_sha256=info['output']))
    for uid,rows in g['analysis'].items():
        for row in rows:
            tables['profile'].append(dict(group=label,block=block,id=uid,index=row['index'],sample=row['sample'],
                warm=row['warm'],convert_cpu_ns=row['convert_cpu_ns'],encode_cpu_ns=row.get('encode_cpu_ns'),
                other_cpu_ns=row.get('other_cpu_ns'),conversion_fraction=row.get('share')))
    for record in g['bindings']:
        tables['bindings'].append(dict(group=label,block=block,**record))
    for key,reason in g['controls'].items():
        tables['controls'].append(dict(group=label,block=block,control=key,reason=reason))


def locate(g,k):
    mode,sample,life=k.split('/')
    if mode=='duo':
        jobs=[r for r in g['timed'] if r['id'].endswith('-duo')]
        data={}
        for p in 'AB':
            selected=[r['rows'][2:] for r in jobs if r['provider']==p]
            duration=median(y['end']-y['start'] for pair in selected for y in pair)
            overlap=median(min(t['end'] for t in pair)-max(t['start'] for t in pair) for pair in selected)
            data[p]=(duration,overlap,None)
        return 'F3 two requests: per-call and overlap wall ns',data
    out={}
    for p in 'AB':
        name=p+'-F1-'+(sample if mode=='cwebp' else mode)
        selected=[r for r in g['analysis'][name] if r['sample']==sample and not r['warm']]
        if life=='first':
            selected=g['analysis'][name][:1]
        require_encode='encode_cpu_ns' in selected[0]
        convert=median(x['convert_cpu_ns'] for x in selected)
        non=median(x['other_cpu_ns'] for x in selected) if require_encode else None
        fraction=median(x['share'] for x in selected) if require_encode else None
        out[p]=(convert,non,fraction)
    return 'F1 convert, remaining encode CPU ns and fraction',out


def check_cell(tables,label,block,k,g,counter,status):
    cell=g['cells'][k]
    trigger=cell['trigger']
    need(counter['trigger']==trigger and counter['slower']==cell['slower'] and
         counter['faster']==cell['faster'] and
         counter['double_ns']==[[2*a,2*b] for a,b in cell['pairs_ns']],'second implementation mismatch')
    ratio=cell['ratio']
    tag=dict(group=label,block=block,key=k)
    tables['cells'].append(dict(**tag,threshold_ppm=cell['threshold_ppm'],
        median_change_pct=relative(ratio['median']),min_change_pct=relative(ratio['low']),
        max_change_pct=relative(ratio['high']),slower=cell['slower'],faster=cell['faster'],
        trigger=trigger,verdict=status,**side_stats('A',cell['A']),**side_stats('B',cell['B'])))
    for i,(a,b) in enumerate(cell['pairs_ns']):
        limit=Fraction(1000000+cell['threshold_ppm'],1000000)
        r=Fraction(b)/Fraction(a)
        tables['pairs'].append(dict(**tag,pair=i,order='AB' if i%2==0 else 'BA',A_ns=a,B_ns=b,
            change_pct=relative(float(r)),slower=int(r>limit),faster=int(r<1/limit)))
    basis,metric=locate(g,k)
    tables['localization'].append(dict(**tag,trigger=trigger,verdict=status,basis=basis,
        A_component=metric['A'][0],B_component=metric['B'][0],A_other=metric['A'][1],
        B_other=metric['B'][1],A_fraction=metric['A'][2],B_fraction=metric['B'][2],
        B_over_A_component=metric['B'][0]/metric['A'][0]))


def join(first,again,dst):
    origin=root/'origin'
    e=root/'evidence'
    cfg=chain(origin)
    receipt=read(origin/'receipt.json')
    hashes={}
    for name in ('parent/scan/report.json','parent/aa/report.json','parent/aa/f3-lock.json',
                 'f3/report.json','independent/counts.json'):
        compare((first/name).read_bytes(),(again/name).read_bytes())
        hashes[name]=dict(first=sha(first/name),replay=sha(again/name))
        if name.startswith('parent/'):
            compare(hashes[name],receipt['components'][name[7:]])
    scan=read(again/'parent/scan/report.json')
    report=read(again/'f3/report.json')
    counts=read(again/'independent/counts.json')
    need(report['replay']=='pending' and report['lock']==LOCK and report['manifest']==sha(e/'manifest.json')
         and report['approval']==sha(e/'approval.json') and report['sdk']==cfg['sdk'],'input chain')
    try:
        compare(report['lock'],report['manifest'])
    except ValueError as exc:
        need(str(exc)=='replay mismatch','comparison self-test')
    else:
        raise ValueError('comparison accepts changed input')
    tables=defaultdict(list)
    groups={}
    for label,current in report['groups'].items():
        for name,result in exercise(label,current,cfg['groups'][label]).items():
            tables['rule_tests'].append(dict(group=label,control=name,result=result))
        ref=counts[label]
        verdicts=current['verdicts']
        counter=Counter(verdicts.values())
        group=dict(group=label,primary=current['primary'],cells=len(verdicts),gain=counter['gain'],
                   regression=counter['regression'],unconfirmed=counter['unconfirmed'],
                   inconclusive=counter['inconclusive'],threshold_ppm=cfg['groups'][label]['thresholds'][PRIMARY])
        ids=cfg['groups'][label]['scan_ids']
        lookup={r['id']:r for r in scan['groups'][label]['rows']}
        for sample,index in ids.items():
            r=lookup[index]
            stats=ref['stats'].get(sample,{})
            need(r['sample']==sample and r['entry']=='encode' and r['calls']==1 and
                 r['formal']['passes']==stats.get('passes',1) and
                 bool(r['diagnostic'])==bool(stats),'scan association')
            tables['scans'].append(dict(group=label,sample=sample,diagnostic=r['diagnostic'],
                diagnostic_iterations=stats.get('iterations'),diagnostic_passes=stats.get('passes'),
                formal_id=index,formal_passes=r['formal']['passes'],trace=r['trace']))
        for block in BLOCKS:
            g=current['blocks'][block]
            tally=ref[block]['totals']
            need(sum(tally[p+'_requests'] for p in 'AB')==sum(max(1,len(t['rows'])) for t in g['timed'])
                 and len(g['timed'])==tally['processes'] and tally['A_calls']==tally['B_calls']
                 and set(g['cells'])==set(ref[block]['cells'])==set(verdicts),'counter mismatch')
            gate=g['gate']
            tables['checks'].append(dict(group=label,block=block,F0=len(g['calibration']),
                expected=g['coverage']['expected']['expected'],observed=g['coverage']['observed']['actual'],
                **tally,controls=len(g['controls']),bindings=len(g['bindings']),scan_passes=gate['passes'],
                cleared=gate['cleared'],session=gate['session'],first_F3=g['timed'][0]['before'],
                successful_processes=sum(x['status']==0 for x in g['timed'])))
            emit_requests(tables,label,block,g)
            for k,status in verdicts.items():
                check_cell(tables,label,block,k,g,ref[block]['cells'][k],status)
            main=g['cells'][PRIMARY]
            group.update({block+'_pct':relative(main['ratio']['median']),block+'_trigger':main['trigger']})
        for k,status in verdicts.items():
            a,b=[current['blocks'][v]['cells'][k] for v in BLOCKS]
            tables['verdicts'].append(dict(group=label,key=k,threshold_ppm=a['threshold_ppm'],
                main_pct=relative(a['ratio']['median']),repeat_pct=relative(b['ratio']['median']),
                main=a['trigger'],repeat=b['trigger'],verdict=status))
        tables['groups'].append(group)
        groups[label]=group
    need(len(tables['verdicts'])==100 and len(tables['pairs'])==1200 and
         len(tables['processes'])==1104 and len(tables['requests'])==7296,'incomplete matrix')
    dst.mkdir()
    for name,rows in sorted(tables.items()):
        write_csv(dst,name,rows)
    result=dict(id='M3-F3-'+report['manifest'][:12]+'-'+hashes['f3/report.json']['replay'][:12],
        components=hashes,manifest=report['manifest'],approval=report['approval'],
        export_approval=sha(here/'approval.json'),lock=LOCK,groups=groups,differences=[],
        counts={k:len(v) for k,v in tables.items()},parent=receipt['id'],scope='locked Linux TCG F3 cells')
    put(dst/'receipt.json',result)
    print(result['id'],hashes['f3/report.json']['replay'],'match',flush=True)


if __name__=='__main__':
    join(*(Path(p).resolve() for p in sys.argv[1:]))

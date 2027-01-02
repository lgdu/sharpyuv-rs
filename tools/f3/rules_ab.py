# SPDX-License-Identifier: BSD-3-Clause
"""Use the previously approved paired rule verbatim. No estimation of new limits."""
from collections import defaultdict
from fractions import Fraction
from statistics import median
from prepare_ab import need
from noise_rules import metrics,outcome,describe,POLICY
from protocol import NAMES,DIRECT,PAIRS,sequence

PLAN=dict(version='M3-F3-v0.7.1',blocks=['main','repeat'],order=['AB','BA']*3,
          repeat='Fresh boot per block and combination. Repeat every cell irrespective of main.',
          mapping={'left':'A','right':'B'},primary='serial/kodim01/warm',
          scope='Use identical SDKs, machine, modes, A/A cap and 6-pair rule in both blocks.',
          comparison='B/A. Strict thresholds, no pooling. Require matching triggers for confirmation.',
          attribution='Independent F1 target process CPU clocks in serial WebPEncode and SharpYuvConvert.',
          statistics='Per block, report every pair, range, median. Raw service counts exclude warmup except first.',
          per_group='Primary latency and secondary results separate. Do not waive any confirmed regression.',
          invalid='Fail closed if either block loses provenance, coverage, probes, requests or outputs.',
          output='sorted JSON, UTF-8 LF, all groups and controls, deterministic, no volatile report metadata')


def provider(stage):
    if stage.startswith('p') and stage!='post':
        return PLAN['mapping'][stage[3:]]
    return 'B' if stage in ('B','post') else 'A'


def schedule(g):
    modes=['serial','duo','rgb','bgra','pad']+([] if g=='S1' else NAMES)
    for p in 'AB':
        for phase in ('F1','F2'):
            for mode in modes:
                yield p+'-'+phase+'-'+mode
    yield 'post-F1-gate'
    yield 'post-F2-serial'
    for mode in modes:
        yield 'return-F2-'+mode
    for i,order in enumerate(PLAN['order']):
        for p in order:
            side='left' if p=='A' else 'right'
            for mode in modes:
                yield f'p{i:02d}{side}-F3-{mode}'


def clocks(t,pairs,mode):
    # In F1 only, CPUCLOCK_SCHED of the inferior excludes GDB's own work.
    if mode=='duo' or mode=='gate':
        return []
    events=t['events']
    prev=0
    for ev in events:
        need(ev['cpu_pid']==t['pid'] and prev<=ev['cpu_ns'] and
             t['resume']<=ev['cpu_read']<=ev['ns']<=t['stop'],'F1 CPU clock')
        prev=ev['cpu_ns']
    out=[]
    for i,(a,z) in enumerate(pairs['SharpYuvConvert']):
        k,warm,_=sequence(mode)[i]
        conv=z['cpu_ns']-a['cpu_ns']
        need(conv>0,'conversion clock')
        row=dict(index=i,sample=NAMES[k],warm=warm,convert_cpu_ns=conv)
        if mode not in DIRECT:
            x,y=pairs['WebPEncode'][i]
            total=y['cpu_ns']-x['cpu_ns']
            need(x['ns']<a['ns']<z['ns']<y['ns'] and total>=conv,'F1 attribution')
            row.update(encode_cpu_ns=total,other_cpu_ns=total-conv,share=conv/total)
        out.append(row)
    return out


def measured(run,key):
    mode,name,life=key.split('/')
    if mode=='cwebp':
        return [run['end']-run['start']],run['bytes']
    rows=run['rows'][:1] if life=='first' else [r for r in run['rows'] if not r['warm'] and
                                              r['sample']==NAMES.index(name)]
    ns=[r['end']-r['start'] for r in rows]
    if life=='two':
        need(len(rows)==2,'dual count')
        ns=[max(r['end'] for r in rows)-min(r['start'] for r in rows)]
    return ns,sum(r['size'] for r in rows)


def aggregate(points,key,p):
    values=[]
    rss=[]
    size=0
    for i in range(PAIRS):
        run=points[i,p][1]
        times,n=measured(run,key)
        values.extend(times)
        size+=n
        rss.append(run['rss_kib'])
    count=len(values)*(2 if key.endswith('/two') else 1)
    return dict(ns=describe(values),total_ns=sum(values),requests=count,bytes=size,
                throughput=count*1e9/sum(values),peak_rss_kib=max(rss))


def calculate(timed,thresholds):
    grouped=defaultdict(dict)
    for r in timed:
        tag,phase,mode=r['id'].split('-')
        slot=int(tag[1:3]),r['provider']
        need(phase=='F3' and provider(tag)==slot[1],'unpaired provider')
        for k,v in metrics(mode,r['rows'],r).items():
            need(slot not in grouped[k] and v>0,'duplicate metric')
            grouped[k][slot]=v,r
    need(set(grouped)==set(thresholds),'cell coverage')
    answer={}
    for k,d in sorted(grouped.items()):
        need(len(d)==2*PAIRS,'incomplete pairs')
        pairs=[[d[i,p][0] for p in 'AB'] for i in range(PAIRS)]
        ratios=[Fraction(b)/Fraction(a) for a,b in pairs]
        cap=thresholds[k]
        limit=Fraction(1000000+cap,1000000)
        stats={p:aggregate(d,k,p) for p in 'AB'}
        need(stats['A']['bytes']==stats['B']['bytes'] and stats['A']['requests']==stats['B']['requests'],
             'different work')
        answer[k]=dict(pairs_ns=pairs,threshold_ppm=cap,ratio=describe(list(map(float,ratios))),
            slower=sum(r>limit for r in ratios),faster=sum(r<1/limit for r in ratios),
            trigger=outcome(ratios,cap),**stats)
    return answer


def decision(first,again):
    need(first['threshold_ppm']==again['threshold_ppm'],'moving threshold')
    x,y=first['trigger'],again['trigger']
    if x==y=='regression-retest':
        return 'regression'
    if x==y=='gain-retest':
        return 'gain'
    return 'inconclusive' if x==y else 'unconfirmed'

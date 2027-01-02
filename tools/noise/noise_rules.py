# SPDX-License-Identifier: BSD-3-Clause
"""Freeze the formula before acquisition. Materialize the limits only from A/A."""
from collections import defaultdict
import csv
from fractions import Fraction
from statistics import median
from prepare import need,read,sha
from protocol import NAMES,PAIRS,DIRECT

POLICY=dict(unit='integer ppm',pairs=6,order='LR RL LR RL LR RL',
    baseline='ceil(1e6 * max over pairs of (max(L,R)/min(L,R)-1)) per cell',
    decision='5 of 6 strict crossings in one direction including the median. Repeat independently.',
    invalid='Any drift, incomplete linkage, probe, missing request, failed call or output difference voids the group.',
    repeat='Require same direction again on fresh complete block. Reproduce and localize regression before switching.',
    scope='Latency only. No pooling across host, model, grade, sample, entry, layout or lifecycle.',
    small='all measurements, median and range. No tail percentile or significance claim.',
    primary='serial/kodim01/warm',new_environment='repeat A/A before A/B',
    activation='Only matching A/B F1 and F2 plus a fresh independent probe exit gate for each timed run.')


def outcome(ratios,ppm):
    need(len(ratios)==PAIRS and all(x>0 for x in ratios),'invalid comparison block')
    cap=Fraction(1000000+ppm,1000000)
    if median(ratios)>cap and sum(x>cap for x in ratios)>=5:
        return 'regression-retest'
    if median(ratios)<1/cap and sum(x<1/cap for x in ratios)>=5:
        return 'gain-retest'
    return 'inconclusive'


def metrics(mode,rows,timer):
    result={}
    if mode in NAMES:
        return {'cwebp/'+mode+'/process':timer['end']-timer['start']}
    if mode=='duo':
        pair=rows[2:4]
        return {'duo/kodim01/two':max(r['end'] for r in pair)-min(r['start'] for r in pair)}
    if mode in DIRECT:
        result[mode+'/scan1/first']=rows[0]['end']-rows[0]['start']
    for k,name in enumerate(NAMES):
        block=[r['end']-r['start'] for r in rows if r['sample']==k and not r['warm']]
        if block:
            result[mode+'/'+name+'/warm']=median(block)
    return result


def describe(samples):
    return dict(n=len(samples),low=min(samples),median=median(samples),high=max(samples))


def limits(timed):
    cells=defaultdict(dict)
    for run in timed:
        tag,phase,mode=run['id'].split('-')
        for key,ns in metrics(mode,run['rows'],run).items():
            i=int(tag[1:3])
            side=tag[3:]
            need(phase=='AA' and ns>0 and (i,side) not in cells[key],'duplicate metric')
            cells[key][i,side]=ns
    derived={}
    for name,points in sorted(cells.items()):
        pairs=[[points[i,'left'],points[i,'right']] for i in range(PAIRS)]
        ratios=[Fraction(max(p))/Fraction(min(p)) for p in pairs]
        ppm=[-(-x.numerator//x.denominator) for x in [(p-1)*1000000 for p in ratios]]
        cap=max(ppm)
        boundary=Fraction(1000000+cap,1000000)
        above=boundary+Fraction(1,1000000)
        need(outcome([boundary]*6,cap)=='inconclusive' and
             outcome([above]*4+[Fraction(1)]*2,cap)=='inconclusive' and
             outcome([above]*5+[Fraction(1)],cap)=='regression-retest' and
             outcome([1/above]*6,cap)=='gain-retest','threshold boundary')
        derived[name]=dict(pairs_ns=pairs,noise_ppm=ppm,threshold_ppm=cap,
                           noise=describe(ppm),time_ns=describe([v for p in pairs for v in p]))
    return derived


def history(e):
    data=[]
    for a in ('x86_64','aarch64'):
        with (e/a/'history.csv').open() as f:
            data.append([{k:r[k] for k in ('name','width','height','input','output','transfer')}
                         for r in csv.DictReader(f)])
    need(data[0]==data[1] and len({r['name'] for r in data[0]})==len(data[0])==40,'historical roster')
    photos=read(e/'scan/roster.json')['photos']
    patterns={'noise':0,'lines':2,'gradient':1,'noise10':0,'lines12':2,'rgb16':1,'noise12MP':0,
              'gradient48MP':1,'pq':1,'hlg':0,'icon32':2,'thumb96':2,'thumb160':0,'thumb12bit':3}
    for r in data[0]:
        name=r['name']
        if name in photos:
            r['photo']=photos[name]
        else:
            r.update(seed='0x12345678',pattern=patterns[name],recipe=sha(e/'noise/oracle.rs'))
        r['matrix']='709Limited' if r['transfer']=='srgb' else '2020Limited'
        r['extra_WebP']=r['transfer']=='srgb' and r['output']=='8'
    return dict(samples=data[0],generator=sha(e/'noise/bench.py'),warmup=2,measured=12,
                direct=['packed RGB','ARGB','padded rows'],status='roster only, no transferable timings')


def lock(e,report):
    s=e/'scan'
    roster=dict(historical=history(e),groups={},policy=POLICY,source=report['manifest'],
                sdk=report['sdk'],scan=report['scan'],version='v0.7-M3-F3-1',B_timing=None,
                configuration=dict(Q=75,method=4,sharp=1,exact=0,threads=0,lossless=0,preprocessing=0,
                                   transfer='sRGB',depth=8,matrix='WebP',metadata='none'),
                samples={n:read(s/'samples.json')[n] for n in NAMES})
    for label,r in report['groups'].items():
        records=r['functions']
        refs={mode:[p+'-'+phase+'-'+mode for p in ['A','B'] for phase in ('F1','F2')]
              for mode in r['modes'] if mode!='gate'}
        expected={'serial','duo',*DIRECT}
        if not label.endswith('-S1'):
            expected.update(NAMES)
        need(set(refs)==expected and set(r['modes'])==expected|{'gate'},'timed roster')
        roster['groups'][label]=dict(thresholds={k:v['threshold_ppm'] for k,v in r['cells'].items()},
            cases={mode:dict(sequence=r['modes'][mode],references={uid:records[uid] for uid in ids})
                   for mode,ids in refs.items()},machine=r['machine'],scan_ids=r['scan_ids'])
    return roster

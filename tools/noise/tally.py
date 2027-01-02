# SPDX-License-Identifier: BSD-3-Clause
"""Supplementary cross-check over an extracted delivery, outside the two formal report runs."""
from pathlib import Path
from collections import Counter,defaultdict
import json,csv,sys,statistics,hashlib

if not __debug__:
    raise RuntimeError('assertions required')

def read(f):
    return json.loads(f.read_bytes())

base=Path(sys.argv[1])
e=base/'evidence'
signed=base/'signed'
cfg=read(base/'independent/aa/f3-lock.json')
tasks=list(csv.DictReader((signed/'requests.csv').open()))
rows=list(csv.DictReader((signed/'cells.csv').open()))
results=read(base/'independent/aa/report.json')
previous=read(base/'independent/scan/report.json')
assert cfg['B_timing'] is None and results['B_timing'] is None
assert len(cfg['historical']['samples'])==40
assert set(cfg['groups'])=={a+'-'+g for a in ('x86_64','aarch64') for g in ('D1','D2','S1')}
for name,sample in cfg['samples'].items():
    for ext in ['rgba','png']:
        assert hashlib.sha256((e/'scan/inputs'/(name+'.'+ext)).read_bytes()).hexdigest()==sample[ext]
calls=Counter()
for group in sorted(cfg['groups']):
    run=e/'raw'/group
    item=cfg['groups'][group]
    report=results['groups'][group]
    arch,grade=group.split('-')
    modes={'serial','duo','rgb','bgra','pad'}
    if grade!='S1':
        modes.update(cfg['samples'])
    assert set(item['cases'])==modes
    for mode,case in item['cases'].items():
        assert set(case['references'])=={p+'-'+f+'-'+mode for p in 'AB' for f in ('F1','F2')}
        for k,r in case['references'].items():
            assert r==report['functions'][k] and r['requests']==len(case['sequence'])
            assert r['trace']==hashlib.sha256((run/k/'trace.json').read_bytes()).hexdigest()
            calls['references']+=1
    scan={r['id']:r for r in previous['groups'][group]['rows']}
    stats={v[0]:v for v in csv.reader((e/'scan/diagnostic'/arch/'stats.csv').open())}
    assert set(item['scan_ids'])==set(cfg['samples'])
    for name,index in item['scan_ids'].items():
        record=scan[index]
        assert (record['entry'],record['sample'],record['calls'])==('encode',name,1)
        count=record['formal']['passes']
        if name=='kodim01':
            assert record['diagnostic'] is None and count==1
        else:
            assert int(stats[name][-1])==count==int(name[-1])
            assert record['diagnostic']==arch+'/diagnostic/'+name
        calls['scan_references']+=1
    control=read(run/'post-F1-gate/trace.json')
    snapshots={s['label']:s for s in control['states']}
    active={c['bp'] for c in control['changes'] if c['action']=='add'}
    assert active=={c['bp'] for c in control['changes'] if c['action']=='delete'}
    for phase in ('F2','F3'):
        state=snapshots['deny-'+phase]
        # A one-shot kernel probe has already been removed after the first hit.
        live={}
        for change in control['changes']:
            if change['ns']>state['ns']:
                continue
            if change['action']=='add':
                live[change['bp']]=change['addr']
            else:
                assert live.pop(change['bp'])==change['addr']
        assert live and not state['allowed'] and {k:addr for k,addr,on in state['probes'] if on}==live
        calls['live_denials']+=1
    assert not snapshots['cleared']['probes'] and snapshots['after']['allowed']
    for f2path in run.glob('*-F2-*/trace.json'):
        trace=read(f2path)
        assert not any(v['probes'] for v in trace['states']) and not trace['changes']
        assert not trace['events'] and not trace['backend_changes']
        calls['F2']+=1
    host=read(run/'host.json')
    cpu=host['mask']
    for m in host['samples']:
        for tid,view in m['raw'].items():
            values=dict(x.split(':\t',1) for x in view)
            assert int(values['Pid'])==int(tid)
            assert int(values['Tgid'])==m['pid']
            assert values['Cpus_allowed_list']=='-'.join(map(str,cpu))
    ref=cfg['groups'][group]['thresholds']
    subset=[v for v in rows if v['group']==group]
    assert set(ref)=={v['key'] for v in subset}
    points=defaultdict(dict)
    for slot in sorted(run.glob('p??*-AA-*')):
        if not slot.is_dir():continue
        tag,_,mode=slot.name.split('-')
        audit=read(slot/'timer.json')
        assert not audit['before']['probes'] and not audit['after']['probes'] and not audit['changes']
        clock=json.loads((slot/'clock.log').read_text().splitlines()[-1])
        assert audit['before']['ns']<clock['start']<clock['end']<audit['after']['ns']
        calls['AA_processes']+=1
        records=[json.loads(x) for x in (slot/'stdout').read_text().splitlines()]
        samples=['scan1','scan2','scan3','kodim01']
        if mode in samples:
            result={'cwebp/'+mode+'/process':clock['end']-clock['start']}
            calls['cwebp']+=1
        elif mode=='duo':
            result={'duo/kodim01/two':max(x['end'] for x in records[2:])-min(x['start'] for x in records[2:])}
            calls['dual']+=len(records)
        else:
            result={}
            for k,sample in enumerate(samples):
                arm=[x['end']-x['start'] for x in records if not x['warm'] and x['sample']==k]
                if arm:result[mode+'/'+sample+'/warm']=statistics.median(arm)
            if mode!='serial':
                result[mode+'/scan1/first']=records[0]['end']-records[0]['start']
                calls['direct']+=len(records)
            else: calls['serial']+=len(records)
        for metric,ns in result.items():points[metric][tag]=int(2*ns)
        calls['warm']+=sum(v['warm'] for v in records)
    assert set(points)==set(ref)
    for metric,arms in points.items():
        assert len(arms)==12
        deltas=[]
        for n in range(6):
            lo,hi=sorted(arms[f'p{n:02d}'+side] for side in ('left','right'))
            deltas.append(((hi-lo)*1000000+lo-1)//lo)
        assert max(deltas)==ref[metric]
        cell=report['cells'][metric]
        assert deltas==cell['noise_ppm'] and statistics.median(deltas)==cell['noise']['median']
        assert sorted(arms.values())==sorted(2*v for pair in cell['pairs_ns'] for v in pair)
        calls['thresholds']+=1
    for api in ['A','B']:
        for path in run.glob(api+'-F1-*'):
            if not path.is_dir():continue
            t=read(path/'trace.json')
            n=sum(x['kind']=='return' and x['fn']=='SharpYuvConvert' and x['result']==1 for x in t['events'])
            assert n==len(read(path/'receipt.json')['records'])
            calls[api+'_F1_conversions']+=n
            f2=read(run/path.name.replace('-F1-','-F2-')/'trace.json')
            assert not f2['events'] and not f2['changes'] and not f2['backend_changes']
    print(group,'host_samples',len(host['samples']),'primary_ppm',ref['serial/kodim01/warm'])
assert len(tasks)==sum(calls[k] for k in ['cwebp','dual','serial','direct'])==3648
assert calls==Counter(AA_processes=552,direct=1728,serial=1440,warm=1296,dual=288,cwebp=192,
                      thresholds=100,A_F1_conversions=304,B_F1_conversions=304,references=184,
                      scan_references=24,live_denials=12,F2=144)
print(dict(calls))

# SPDX-License-Identifier: BSD-3-Clause
"""Second implementation. No imports from the scheduler, scorer or first report."""
from collections import Counter,defaultdict
import csv
import hashlib
import json
import os
from pathlib import Path
import sys

root=Path(__file__).resolve().parents[1]
origin=root/'origin'
e=root/'evidence'
names=('scan1','scan2','scan3','kodim01')
direct=('rgb','bgra','pad')


def require(ok,msg):
    if not ok:
        raise ValueError(msg)


def read(f):
    return json.loads(f.read_bytes())


def digest(f):
    return hashlib.sha256(f.read_bytes()).hexdigest()


def raw_timing(path,mode,reference):
    audit=read(path/'timer.json')
    status=(path/'clock.log').read_text().splitlines()
    timer=json.loads(status[-1])
    require(audit['id']==path.name and audit['exit']==timer['status']==0 and
            not audit['before']['probes'] and not audit['after']['probes'] and not audit['changes'] and
            audit['before']['ns']<timer['start']<timer['end']<audit['after']['ns'] and
            status[1].split()==['TracerPid:','0'],'unclean time interval')
    rows=[json.loads(x) for x in (path/'stdout').read_text().splitlines()]
    receipt=read(path/'receipt.json')
    require(receipt['records']==reference and len(rows)==(0 if mode in names else len(reference)),
            'functional receipt mismatch')
    for i,r in enumerate(rows):
        require(r['i']==i and r['pid']==timer['pid'] and r['result']==1 and not r['error'] and
                timer['start']<r['start']<r['end']<timer['end'] and r['size']==reference[i]['output'][1],
                'invalid invocation')
    metrics={}
    if mode in names:
        metrics['cwebp/'+mode+'/process']=2*(timer['end']-timer['start'])
    elif mode=='duo':
        first,second=rows[-2:]
        require(first['tid']!=second['tid'] and max(first['start'],second['start'])<
                min(first['end'],second['end']),'sequential requests')
        metrics['duo/kodim01/two']=2*(max(first['end'],second['end'])-min(first['start'],second['start']))
    else:
        if mode in direct:
            metrics[mode+'/scan1/first']=2*(rows[0]['end']-rows[0]['start'])
        for k,sample in enumerate(names):
            if mode in direct and k in (1,2):
                continue
            ns=sorted(r['end']-r['start'] for r in rows if not r['warm'] and r['sample']==k)
            require(len(ns)==(1 if k==3 else 4),'unexpected repeat count')
            metrics[mode+'/'+sample+'/warm']=ns[len(ns)//2]+ns[(len(ns)-1)//2]
    return metrics,len(reference),sum(r['warm'] for r in rows),audit['before']['ns'],audit['after']['ns']


def inspect(path,case,grade):
    modes=['serial','duo',*direct]+([] if grade=='S1' else list(names))
    need_ids=[]
    totals=Counter()
    basis={}
    require(set(case['cases'])==set(modes),'frozen modes')
    for mode in modes:
        for role in ['A','B']:
            key=role+'-F1-'+mode
            ref=read(path/key/'receipt.json')['records']
            require(ref==basis.setdefault(mode,ref),'A/B receipt drift')
            tr=read(path/key/'trace.json')
            n=sum(v['kind']=='return' and v['fn']=='SharpYuvConvert' and v['result']==1 for v in tr['events'])
            require(n==len(ref)==len(case['cases'][mode]['sequence']),'missing conversion')
            totals[role+'_calls']+=n
            require(digest(path/key/'trace.json')!=case['cases'][mode]['references'][key]['trace'],
                    'reused F1')
    for f in path.glob('*-F2-*/trace.json'):
        t=read(f)
        require(not t['changes'] and not t['backend_changes'] and not t['events'] and
                not any(s['probes'] for s in t['states']),'F2 still bound')
        totals['F2']+=1
    require(totals['F2']==3*len(modes)+1,'F2 coverage')
    gate=read(path/'post-F1-gate/trace.json')
    for state in gate['states']:
        if state['label'] not in ('deny-F2','deny-F3'):
            continue
        live={}
        for c in gate['changes']:
            if c['ns']<=state['ns']:
                if c['action']=='add':
                    live[c['bp']]=c['addr']
                else:
                    require(live.pop(c['bp'])==c['addr'],'unmatched release')
        require(live and not state['allowed'] and live=={bp:pc for bp,pc,on in state['probes'] if on},
                'not a live probe test')
        totals[state['label']]+=1
    require(totals['deny-F2']==totals['deny-F3']==1,'denial count')
    last=gate['finish']
    arms=defaultdict(dict)
    for i in range(6):
        for role in ('AB' if i%2==0 else 'BA'):
            slot='p%02d%s-F3'%(i,'left' if role=='A' else 'right')
            deployment=read(path/(slot+'.json'))
            require(deployment['provider']==role,'wrong provider')
            for mode in modes:
                uid=slot+'-'+mode
                need_ids.append(uid)
                values,n,w,start,end=raw_timing(path/uid,mode,basis[mode])
                require(start>last,'reordered slot')
                last=end
                totals['processes']+=1
                totals[role+'_requests']+=n
                totals['warm']+=w
                for k,v in values.items():
                    arms[k][i,role]=v
    require(sorted(need_ids)==sorted(f.name for f in path.glob('*-F3-*') if f.is_dir()),'F3 coverage')
    require(set(arms)==set(case['thresholds']),'threshold roster')
    result={}
    for k,arm in sorted(arms.items()):
        factor=1000000+case['thresholds'][k]
        pairs=[[arm[i,'A'],arm[i,'B']] for i in range(6)]
        up=sum(b*1000000>a*factor for a,b in pairs)
        down=sum(a*1000000>b*factor for a,b in pairs)
        # With at least five strict crossings, both central observations must cross.
        trigger='regression-retest' if up>=5 else 'gain-retest' if down>=5 else 'inconclusive'
        result[k]=dict(double_ns=pairs,slower=up,faster=down,trigger=trigger)
    return dict(cells=result,totals=dict(totals))


def run():
    lock=read(origin/'f3-lock.json')
    result={}
    for a in ('x86_64','aarch64'):
        diag={r[0]:r for r in csv.reader((origin/'evidence/scan/diagnostic'/a/'stats.csv').open())}
        for grade in ('D1','D2','S1'):
            label=a+'-'+grade
            case=lock['groups'][label]
            data={name:inspect(e/name/'raw'/label,case,grade) for name in ('main','repeat')}
            data['stats']={k:dict(iterations=int(v[-2]),passes=int(v[-1])) for k,v in diag.items()}
            result[label]=data
    return result


if __name__=='__main__':
    cwd=Path.cwd()
    require(sys.flags.isolated and not list(cwd.iterdir()),'new directory')
    std=Path(os.__file__).resolve().parent
    def guard(event,args):
        if event.startswith(('socket.','subprocess.','os.exec','os.system','os.fork','os.spawn','os.posix_spawn')):
            raise RuntimeError(event)
        if event in ('open','os.listdir','os.scandir') and not isinstance(args[0],int):
            p=Path(args[0] or '.').resolve()
            if event=='open' and args[2] & (os.O_RDWR|os.O_WRONLY|os.O_CREAT|os.O_TRUNC):
                require(p==cwd/'counts.json','write')
            else:
                require(p.is_relative_to(e) or p.is_relative_to(origin) or p.is_relative_to(std),'read '+str(p))
    sys.addaudithook(guard)
    data=run()
    with Path('counts.json').open('x') as f:
        json.dump(data,f,sort_keys=True,separators=(',',':'))
        f.write('\n')

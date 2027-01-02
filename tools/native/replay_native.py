#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Replay sealed native M3 data in an empty directory. No builds or timing."""
import csv
from collections import Counter
from copy import deepcopy
from fractions import Fraction
import hashlib
import json
import os
from pathlib import Path
from statistics import median
import sys
import tarfile

e=Path(sys.argv[1]).resolve()
base=e.parent
here=Path(__file__).resolve().parent


def digest(p):
    with p.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()


def trust(ok,key):
    if not ok:
        raise ValueError(key)


def manifest(root):
    result={}
    for f in sorted(root.rglob('*')):
        if f.is_file() and not f.is_symlink():
            trust(not f.stat().st_mode&0o222,'writable evidence')
            result[str(f.relative_to(root))]=[f.stat().st_size,digest(f)]
    return result


def audit():
    trust(not any(Path.cwd().iterdir()),'use an empty directory')
    trust(digest(base/'reader.json')==sys.argv[2],'reader drift')
    approval=json.loads((base/'reader.json').read_bytes())
    trust(approval['python']==sys.version and approval['interpreter']==digest(Path(sys.executable)) and
          approval['files']==manifest(here),'reader tools')
    trust(digest(e/'seal.json')==approval['seal'],'seal drift')
    seal=json.loads((e/'seal.json').read_bytes())
    trust(digest(e/'manifest.json')==seal['manifest'],'manifest drift')
    files=manifest(e)
    for key in ('seal.json','manifest.json'):
        files.pop(key)
    expected=json.loads((e/'manifest.json').read_bytes())
    trust(set(files)==set(expected) and len(files)==seal['files'],'missing raw evidence')
    for k in files:
        trust(files[k]==expected[k],'object mismatch '+k)
    links={str(f.relative_to(e)):os.readlink(f) for f in e.rglob('*') if f.is_symlink()}
    trust(links==seal['links'],'link drift')
    return seal


seal=audit()
sys.path.insert(0,str(e/'gate'))
import timing
from timing import v,read,need,pre,GRADES,pr,b,a,roster,sha,PRIMARY
from plan import jobs as derive, POLICY
from noise_rules import outcome
from planes import compare as compare_bytes


def consistency():
    need(seal['lock']==sha(e/'lock.json') and seal['approval']==sha(e/'approval.json') and
         seal['native']==a and a in ('x86_64','aarch64'),'native identity')
    need(read(pre/'policy.json')==POLICY,'policy drift')
    original=v.cfg['machine']
    need(original['uname'][0]=='Linux' and original['uname'][4]==a and
         ('avx2' in original['cpu'] if a=='x86_64' else 'asimd' in original['cpu']),'CPU feature')
    prev=original['monotonic']
    for block in POLICY['stages']:
        folder=e/'raw'/block
        gate={'functional':'approval','noise':'functional'}.get(block,'lock')
        for part in ('before','after'):
            info=read(folder/(part+'.json'))
            host=info['host']
            need(info['approval']==seal['approval'] and info['gate']==sha(e/(gate+'.json')) and
                 all(host[k]==original[k] for k in ('boot','uname','affinity','quota','python')) and
                 host['monotonic']>prev,'machine or gate changed')
            prev=host['monotonic']
        for g in GRADES:
            session=read(folder/g/'session.json')
            need(read(folder/'before.json')['host']['monotonic']<session['start']<session['stop']<prev
                 and session['block']==block and session['grade']==g,'session chronology')
            need(session['cmd'][0] in v.cfg['tools'] and
                 session['cmd'][-1]==session['env']['NATIVE_DIR']+'/pre/batch.py','unapproved observer')
        cache=list((folder/'generated-cache').glob('*.pyc'))
        need(len(cache)<=1 and all(sha(f)==sha(e/'raw/functional/generated-cache'/f.name)
                                    for f in cache),'observer cache drift')
    approved=read(pre/'lock.json')['sdk'][a]
    with tarfile.open(pre/a/'sdk.tar.gz') as package:
        for name in ('libsharpyuv.a','libsharpyuv.so.0.1.2'):
            content=package.extractfile('sdk/lib/'+name).read()
            need(hashlib.sha256(content).hexdigest()==sha(pre/a/'B'/name),'archive entity drift')
    need(b['webp_archive']==approved['libwebp'] and b['parent']==approved['archive'] and b['d1']==approved['dynamic']
         and b['shared'][v.identity.WEB]['sha256']==approved['shared'] and b['B']['archive']==sha(pre/a/'B/libsharpyuv.a')
         and b['B']['sharp']['sha256']==sha(pre/a/'B/libsharpyuv.so.0.1.2'),'SDK identity')
    need(b['shared']['cwebp']['sha256']==approved['cwebp'] and
         sha(pre/a/'libwebp.a')==approved['libwebp'] and
         sha(pre/a/'libwebp.so.7.2.0')==approved['shared'],'upstream identity')
    need(seal['closed']>read(e/'raw/repeat/after.json')['host']['ns'],'early seal')
    targets=original['affinity']
    for i,g in enumerate(GRADES):
        for block,expected in derive(pre,a,g,b,[targets[2+i] if len(targets)>=5 else targets[0],1]):
            need(expected==read(pre/'jobs'/g/(block+'.json')),'selection, order or arguments changed')
            d=e/'raw'/block/g
            for file in d.glob('*.stage'):
                s=v.unpack(file)
                p=s['provider']
                old=read(pre/'scan/parents'/a/'runtime.json')[p]
                tree=s['before']
                for path,value in old.items():
                    if g=='S1' and (path.startswith(b['cwd']+'/dynamic/') or
                                    (file.name=='F0-F1.stage' and path.endswith('/upstream/client'))):
                        continue
                    key='link' if 'link' in value else 'sha256'
                    need(tree[path][key]==value[key],'runtime identity '+path)
                if g=='D2':
                    extra={k for k in tree if k not in old and not k.startswith(b['cwd']+'/inputs/')}
                    need(extra=={b['shared'][n]['path'] for n in ('direct','webp','photo')},'D2 extra content')


def reject_controls(g):
    result={}
    def reject(key,message,func,*args):
        try:
            func(*args)
        except ValueError as ex:
            need(message in str(ex),'wrong rejection '+key+' '+str(ex))
            result[key]=str(ex)
        else:
            raise ValueError('accepted '+key)
    path=e/'raw/functional'/g
    gate=v.unpack(path/'post-F1-gate.z')['trace']
    for name in ('WebPEncode','scan.end','SharpYuvInit'):
        bp=next(c['bp'] for c in gate['changes'] if c.get('fn')==name and c.get('kind')=='entry')
        bad=deepcopy(gate)
        bad['changes']=[c for c in bad['changes'] if (c['action'],c['bp'])!=('delete',bp)]
        reject('remove '+name,'unreleased '+str(gate['session'])+'/'+str(bp),pr.ledger,bad)
    for state in gate['states']:
        if state['label'].startswith('deny-'):
            reject(state['label'],'function probe active',pr.empty,state)
    t=v.unpack(e/'raw/main'/g/'main-legacy0L-serial.z')['timer']
    for key in ('before','after'):
        reject('no '+key,'missing timing gate',pr.no_probes,{k:x for k,x in t.items() if k!=key})
    reject('interval rebind','interval rebind',pr.no_probes,dict(t,changes=[['created',1]]))
    f2=v.unpack(path/'A-F2-serial.z')['trace']
    reject('F2 for F3','missing timing gate',pr.no_probes,f2)
    full=read(pre/'jobs'/g/'main.json')
    first=full[0]
    ref=read(path/'reference.json')['serial']
    stage=v.unpack(e/'raw/main'/g/'legacy0L-F3.stage')
    reject('swap provider','mapping identity',timing.mapping,t,stage['before'],ref['images']['B'])
    reject('omit photo on both sides','population mismatch',v.coverage,g,'main',
           [j for j in full if j['mode']!='photo_gallery1'])
    reject('duplicate','population mismatch',v.coverage,g,'main',[first]+full[1:-1]+[first])
    packet=v.unpack(path/'A-F1-serial.z')
    rows=packet['stdout'].splitlines()
    row=json.loads(rows[0])
    rows[0]=json.dumps(dict(row,fresh=0))
    reject('stale import','stale picture',v.verify_rows,first,dict(packet,stdout='\n'.join(rows)),row['pid'],False)
    for mode in ('bgra','photo_gallery1'):
        pair=[]
        for side in 'AB':
            info=v.unpack(path/(side+'-F1-'+mode+'.z'))
            size=json.loads(info['stdout'].splitlines()[0])['size']
            pair.append((e/'raw/blobs'/info['output']).read_bytes()[:size])
        w,h=v.dims['scan1']
        direct=mode=='bgra'
        case=dict(width=w,height=h,output='YUV' if direct else 'WebP',
                  consumer='direct' if direct else 'webp',params={'depth':8})
        compare_bytes(case,*pair)
        bad=bytearray(pair[1])
        offset=(w+8)*h if direct else 12
        bad[offset]^=1
        reject('changed '+mode,'U [0, 0]' if direct else 'WebP byte 12',
               compare_bytes,case,pair[0],bytes(bad))
    for side in ('A','B'):
        calls=v.unpack(path/(side+'-F1-photo_gallery1.z'))['trace']
        truncated=deepcopy(calls)
        truncated['events'].pop()
        reject(side+' truncated','event count',v.events.lifecycle,truncated,'F1')
    return result


def table(name,data):
    with open(name+'.csv','x',newline='') as f:
        w=csv.DictWriter(f,fieldnames=data[0],lineterminator='\n')
        w.writeheader()
        w.writerows(data)


def describe(cells):
    stats={}
    for marker,side in [('L','A'),('R','B')]:
        raw=[s for (i,p),(_,samples,_,_) in cells.items() if p==marker for s in samples]
        total=sum(raw)
        count=len(raw)
        stats.update({side+'_'+k:v for k,v in dict(n=count,min_ns=min(raw),median_ns=median(raw),
            max_ns=max(raw),total_ns=total,requests_per_s=count*1e9/total,
            output_bytes=sum(val[2] for (_,s),val in cells.items() if s==marker),
            peak_kib=max(val[3] for (_,s),val in cells.items() if s==marker)).items()})
    return stats


def score(points,cap):
    ratios=[Fraction(y)/Fraction(x) for x,y in points]
    threshold=Fraction(1000000+cap,1000000)
    return dict(change_pct=round(float(median(ratios)-1)*100,6),
                low_pct=round(float(min(ratios)-1)*100,6),high_pct=round(float(max(ratios)-1)*100,6),
                slower=sum(r>threshold for r in ratios),faster=sum(r*threshold<1 for r in ratios),
                trigger=outcome(ratios,cap))


def compare(g,lock,runs):
    verdicts=[]
    tables=[]
    pairs=[]
    for key,cap in sorted(lock['limits'].items()):
        data={}
        for block,(points,cells,_) in runs.items():
            item=score(points[key],cap)
            data[block]=item
            for i,(x,y) in enumerate(points[key]):
                pairs.append(dict(grade=g,block=block,key=key,pair=i,A_ns=x,B_ns=y,ratio=y/x))
            if key==PRIMARY:
                combine={(i,n,s):cells['photo/'+n+'/warm'][i,s] for i in range(6)
                         for n in roster.NAMES for s in 'LR'}
                use={(i*26+roster.NAMES.index(n),s):val for (i,n,s),val in combine.items()}
            else:
                use=cells[key]
            stats=describe(use)
            if key=='duo/kodim01/two':
                for side in 'AB':
                    stats[side+'_requests_per_s']*=2
            tables.append(dict(grade=g,block=block,key=key,threshold_ppm=cap,**item,**stats))
        x,y=data['main'],data['repeat']
        verdict=('unconfirmed' if x['trigger']!=y['trigger'] else x['trigger'].removesuffix('-retest'))
        verdicts.append(dict(grade=g,key=key,threshold_ppm=cap,main_pct=x['change_pct'],
            repeat_pct=y['change_pct'],main=x['trigger'],repeat=y['trigger'],verdict=verdict))
    return verdicts,tables,pairs


def process():
    consistency()
    func=v.gate()
    need(json.loads(json.dumps(func))==read(e/'functional.json'),'functional recomputation')
    detail=[]
    limits=timing.noise(func,detail)
    need(limits==read(e/'lock.json'),'threshold recomputation')
    report=dict(architecture=a,scope='native Linux, exact machine, SDK and request order',
                seal=seal,groups={},bindings=len(v.bindings),negative={})
    report['policy']=sha(pre/'policy.json')
    report['sdk']=sha(pre/a/'sdk.tar.gz')
    report['libwebp_a']=b['webp_archive']
    report['prior_watch']=(['D1/cwebp/scan3/process'] if a=='aarch64' else
                           [g+'/serial/scan3/warm' for g in GRADES]+['D2/cwebp/scan3/process'])
    decisions=[]
    stats=[]
    pairs=[]
    for g in GRADES:
        report['negative'][g]=reject_controls(g)
        runs={block:timing.collect(g,block,func,detail) for block in ('main','repeat')}
        outcomes,data,raw=compare(g,limits['groups'][g],runs)
        decisions+=outcomes
        stats+=data
        pairs+=raw
        primary=next(r for r in outcomes if r['key']==PRIMARY)
        regressions=[r['key'] for r in outcomes if r['verdict']=='regression']
        reference=func['groups'][g]
        report['groups'][g]=dict(primary=primary,counts=dict(Counter(x['verdict'] for x in outcomes)),
            regressions=regressions,coverage=len(outcomes),functional=len(reference['records']),
            conversions=sum(calls or 0 for n,calls,h in reference['records'].values()),
            probes=len([r for r in v.bindings if r['grade']==g]),
            calibration=len(reference['calibration'])-1,gate=reference['calibration']['scan'],
            discarded=dict(noise=limits['groups'][g]['rejected'],**{k:x[2] for k,x in runs.items()}),
            default_candidate=primary['verdict']=='gain' and not regressions)
        print(g,primary['verdict'],regressions,flush=True)
    report['prior_watch']={k:next(r for r in decisions if r['grade']+'/'+r['key']==k)
                           for k in report['prior_watch']}
    table('verdicts',decisions)
    table('cells',stats)
    table('pairs',pairs)
    table('timing',detail)
    table('bindings',v.bindings)
    table('profile',v.profiles)
    functional=[]
    for g in GRADES:
        for j,info,tree,snap in v.meta(g,'functional'):
            if j['stage']=='F0':
                continue
            calls=func['groups'][g]['records'][j['id']][1]
            tr=info['trace']
            functional.append(dict(grade=g,id=j['id'],phase=j['phase'],mode=j['mode'],
                 exe=j['exe'],provider=j['case']['provider'],pid=tr['pid'],ticks=tr['ticks'],
                 start=tr['start'],end=tr['finish'],calls=calls,session=tr['session'],output=info['output'],
                 initial=len(tr['states'][0]['probes']),final=len(tr['states'][-1]['probes'])))
    table('functions',functional)
    with open('report.json','x') as f:
        json.dump(report,f,sort_keys=True,indent=2)
        f.write('\n')


if __name__=='__main__':
    process()

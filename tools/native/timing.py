# SPDX-License-Identifier: BSD-3-Clause
"""Process attribution, independent noise limits and paired statistics."""
from collections import defaultdict
from fractions import Fraction
import math
from statistics import median
from pathlib import Path
import json
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import verify_native as v
from verify_native import (e,pre,read,put,sha,need,files,b,a,cfg,GRADES,pr,roster,seq,
                           verify_rows)
from noise_rules import outcome

PRIMARY='photo/all26/warm'
KEYS=['serial/scan3/warm','cwebp/scan3/process']


def mapping(timer,tree,expected):
    root=timer['cmd'][1]
    actual={}
    code=set()
    for line in timer['maps'].splitlines():
        parts=line.split(None,5)
        if len(parts)!=6 or not parts[5].startswith('/'):
            continue
        pc,flags,offset,dev,ino,path=parts
        need(path.startswith(root+'/'),'outside runtime')
        name=path[len(root):]
        meta=tree[name]
        need(int(ino)==meta['inode'] and [int(x,16) for x in dev.split(':')]==meta['dev'],
             'mapping file identity')
        actual[name]=meta['sha256']
        if 'x' in flags:
            code.add(name)
    need(actual==expected and timer['cmd'][8] in code,'mapping identity')
    need(all(n in code for n in expected if n.startswith(b['cwd']+'/dynamic/lib/libwebp.so.')
             or n.startswith(b['cwd']+'/dynamic/lib/libsharpyuv.so.')),'provider text mapping')
    return sorted(actual)


def stats(timer,j,tree,snap,expected,discard=False):
    pr.no_probes(timer)
    cmd=timer['cmd']
    need(timer['id']==j['id'] and timer['session']==snap['session'] and
         timer['backend']=='16.3' and timer['clock']=='CLOCK_MONOTONIC' and
         cmd[1:3]==[snap['root'],b['cwd']] and cmd[8:]==j['argv'] and
         cmd[5:8]==[str(j['cpu']),'1',','.join(sorted(expected))] and
         cmd[0].endswith('/pre/photo/clock') and cmd[3].endswith('/'+j['id']+'/stdout')
         and cmd[4].endswith('/'+j['id']+'/maps') and not timer['errors'],'timing command')
    lines=timer['raw'].splitlines()
    r=json.loads(lines[1])
    pid=r['pid']
    need(int(lines[0].split()[0])==pid and int(lines[0].split()[21])>0 and
         timer['before']['ns']<=timer['launch']<r['start']<r['end']<timer['finish']<=timer['after']['ns']
         and not r['status'] and r['cpu']==j['cpu'] and r['rss_kib']>0,'child metadata')
    r['ticks']=int(lines[0].split()[21])
    if discard:
        need(not r['sample'] and not r['ok'] and timer['exit']==3,'unapproved retry')
    else:
        status={p.split(':')[0]:p.split(':',1)[1].strip() for p in lines[2:] if ':' in p}
        need(r['ok']==1 and r['start']<r['sample']<r['end'] and timer['exit']==0 and
             int(status['Pid'])==pid and int(status['TracerPid'])==0 and
             status['Cpus_allowed_list']==str(j['cpu']),'process status or trace')
        mapping(timer,tree,expected)
    return r


def metric_rows(j,rows,r):
    mode=j['mode']
    if not rows:
        return {'cwebp/'+mode+'/process':[r['end']-r['start']]}
    for item in rows:
        need(r['start']<item['start']<item['end']<r['end'],'outside interval')
    if mode=='duo':
        for x,y in (rows[:2],rows[2:]):
            need(max(x['start'],y['start'])<min(x['end'],y['end']),'non-overlap')
        return {'duo/kodim01/two':[max(z['end'] for z in rows[2:])-min(z['start'] for z in rows[2:])]}
    if mode.startswith('photo_'):
        return {'photo/'+mode[6:]+'/warm':[rows[-1]['end']-rows[-1]['start']]}
    points=defaultdict(list)
    if mode in pr.DIRECT:
        points[mode+'/scan1/first']=[rows[0]['end']-rows[0]['start']]
    for row in rows:
        if not row['warm']:
            points[mode+'/'+pr.NAMES[row['sample']]+'/warm'].append(row['end']-row['start'])
    return points


def check_refs(g,j,item):
    mode=j['mode']
    p=j['case']['provider']
    data=item['groups'][g]
    refs=data['refs'][mode]
    for phase in ('F1','F2'):
        n,calls,h=data['records'][p+'-'+phase+'-'+mode]
        need(n==len(seq(mode)) and calls==(n if phase=='F1' else None) and
             refs['output']==h,'missing function reference')
    return refs


def collect(g,block,functional,detail=None):
    cells=defaultdict(dict)
    seen=set()
    retries=[]
    last_end=0
    for j,info,tree,snap in v.meta(g,block):
        side=j['slot']
        i=j['pair']
        provider='A' if side=='L' or block=='noise' else 'B'
        need(j['case']['provider']==provider and j['stage']==j['family']+str(i)+side,
             'wrong side')
        ref=check_refs(g,j,functional)
        expected=ref['images'][provider]
        need(len(info['rejected'])<=3,'retry budget')
        for t in info['rejected']:
            r=stats(t,j,tree,snap,expected,True)
            need(last_end<t['before']['ns'] and t['output']==ref['output'],'retry order or output')
            last_end=t['after']['ns']
            retries.append([j['id'],r['pid']])
        t=info['timer']
        r=stats(t,j,tree,snap,expected)
        need(last_end<t['before']['ns'],'timing order')
        last_end=t['after']['ns']
        identity=(r['pid'],r['ticks'])
        need(identity not in seen,'duplicate process')
        seen.add(identity)
        rows=verify_rows(j,info,r['pid'],True)
        need(info['output']==ref['output'] and info['bytes']==(e/'raw/blobs'/info['output']).stat().st_size,
             'timed output drift')
        packet=metric_rows(j,rows,r)
        for key,samples in packet.items():
            need((i,side) not in cells[key] and min(samples)>0,'duplicate observation')
            if not rows:
                size=info['bytes']
            elif key.endswith('/first'):
                size=rows[0]['size']
            else:
                size=sum(row['size'] for row in rows if not row['warm'] and (
                    j['mode'].startswith('photo_') or pr.NAMES[row['sample']]==key.split('/')[1]))
            cells[key][i,side]=(median(samples),samples,size,r['rss_kib'])
        if detail is not None:
            detail.append(dict(grade=g,block=block,id=j['id'],program=j['exe'],provider=provider,
                pid=r['pid'],ticks=r['ticks'],cpu=r['cpu'],mode=j['mode'],pair=i,slot=side,
                session=t['session'],before=t['before']['ns'],start=r['start'],sample=r['sample'],
                stop=r['end'],after=t['after']['ns'],changes=len(t['changes']),
                requests=len(rows) or 1,successes=len(rows) or 1,output=info['output'],bytes=info['bytes'],
                rss_kib=r['rss_kib'],rejected=len(info['rejected']),F1=provider+'-F1-'+j['mode'],
                F2=provider+'-F2-'+j['mode']))
    need(len(cells)==(40 if g=='S1' else 69),'metric count '+g+' '+str(len(cells)))
    points={}
    for key,cell in sorted(cells.items()):
        need(len(cell)==12,'pair population')
        points[key]=[[cell[i,s][0] for s in 'LR'] for i in range(6)]
    points[PRIMARY]=[[math.prod(cells['photo/'+name+'/warm'][i,s][0] for name in roster.NAMES)**(1/26)
                      for s in 'LR'] for i in range(6)]
    return points,cells,retries


def noise(functional,detail=None):
    records={}
    for g in GRADES:
        points,cells,retries=collect(g,'noise',functional,detail)
        caps={}
        for k,pairs in sorted(points.items()):
            ratios=[Fraction(max(pair))/Fraction(min(pair)) for pair in pairs]
            caps[k]=math.ceil((max(ratios)-1)*1000000)
        records[g]=dict(limits=caps,AA=points,rejected=retries)
        print(g,'AA',len(points),'cells',len(retries),'rejected attempts',flush=True)
    return dict(approval=sha(e/'approval.json'),functional=sha(e/'functional.json'),
                policy=sha(pre/'policy.json'),groups=records,primary=PRIMARY,
                noise_files=files(e/'raw/noise'),samples=sha(pre/'lock.json'))


if __name__=='__main__':
    result=noise(read(e/'functional.json'))
    put(e/'lock.json',result)
    (e/'lock.json').chmod(0o444)
    print('lock',sha(e/'lock.json'))

# SPDX-License-Identifier: BSD-3-Clause
"""Independent photo inspection. Does not import the scheduler, fixture builder or SDK."""
import json
from collections import Counter
from pathlib import Path
from roster import HOSTS, NAMES, ENTRIES, REV, sha
from planes import need

def load(e):
    lock=json.loads((e/'roster.json').read_bytes())
    need(lock['revision']==REV and lock['hosts']==HOSTS and lock['entries']==ENTRIES
         and lock['counts']=={'D1':[104,52],'D2':[104,52],'S1':[78,26]}
         and lock['providers']==['A','B'] and lock['phases']==['F1','F2']
         and sorted(lock['photos'])==sorted(NAMES) and len(NAMES)==len(set(NAMES))==26,'authority')
    for name,s in lock['photos'].items():
        for ext in ['rgba','png']:
            need(sha((e/'inputs'/(name+'.'+ext)).read_bytes())==s[ext],'locked input '+name)
    return lock

def photo_key(r):
    return (r['arch'],r['environment'],r['grade'],r['provider'],r['phase'],r['entry'],r['sample'])

def key(r):
    return (*photo_key(r),r['config'],r['repeat'])

def inspect(lock,rows):
    expected={}
    totals={}
    for arch,host in HOSTS.items():
        for grade in ('D1','D2','S1'):
            for p in ('A','B'):
                for f in ('F1','F2'):
                    group=(arch,host,grade,p,f)
                    totals['/'.join(group)]=[0,0]
                    for entry in (['convert','explicit','encode'] if grade=='S1'
                                  else ['convert','explicit','encode','cwebp']):
                        for name in NAMES:
                            expected[(*group,entry,name)]=lock['photos'][name]
    seen=Counter()
    failures={k:[] for k in ['missing','duplicate','extra','input','configuration','output']}
    for r in rows:
        if r['scope']!='formal' or r['config']!='main' or r['repeat']!=1:
            continue
        if r['sample'] not in NAMES and r['group']!='photo':
            continue
        k=photo_key(r)
        seen[k]+=1
        if k not in expected:
            failures['extra'].append(k)
            continue
        s=expected[k]
        entry,name=k[-2:]
        ext='png' if entry=='cwebp' else 'rgba'
        if (r['input']!=s['mapping'][entry] or r['digest']!=s[ext] or r['pixels']!=s['rgba']
                or (r['width'],r['height'])!=(s['width'],s['height'])):
            failures['input'].append(k)
        if dict(r['params'],config=r['config'],repeat=r['repeat'])!=lock['primary'] or r['group']!='photo':
            failures['configuration'].append(k)
        if r['output']!=ENTRIES[entry] or not r.get('valid',True):
            failures['output'].append(k)
        tally=totals['/'.join(k[:5])]
        tally[0]+=1
        tally[1]+=int(r['output']=='WebP' and r.get('valid',True))
    failures['missing']=sorted(k for k in expected if not seen[k])
    failures['duplicate']=sorted(k for k,n in seen.items() if n>1)
    faults={kind:sorted(keys) for kind,keys in failures.items() if keys}
    if not faults:
        for group,counts in totals.items():
            need(counts==lock['counts'][group.split('/')[2]],'per-group counts '+group)
    return dict(groups=totals,issues=faults)

def check(lock,rows):
    report=inspect(lock,rows)
    need(not report['issues'],'independent coverage '+str(report['issues'])[:800])
    return report

def controls(lock,expected,actual):
    target=('aarch64',HOSTS['aarch64'],'D2','B','F2','cwebp','gallery5')
    report={}
    def iskey(row,k):
        return photo_key(row)==k and row['config']=='main' and row['scope']=='formal' and row['repeat']==1
    def reject(label,records,reason):
        faults=inspect(lock,records)['issues']
        need(faults==reason,label+' wrong rejection '+str(faults)[:250])
        report[label]=faults
    damaged=[]
    for side,rows in [('expected',expected),('actual',actual)]:
        subset=[r for r in rows if not iskey(r,target)]
        damaged.append(Counter(key(r) for r in subset))
        reject(side+'-common-deletion',subset,{'missing':[target]})
        fake=lock['photos']['gallery1']
        copy=[dict(r,digest=fake['png'],pixels=fake['rgba']) if iskey(r,target) else r for r in rows]
        need(len(rows)==len(copy),'substitution changed count')
        reject(side+'-same-name-other-pixels',copy,{'input':[target]})
    need(damaged[0]==damaged[1],'common deletion must fool a pairwise comparison')
    missing=target[:-2]+('encode','kodim01')
    dup=target[:-2]+('encode','kodim02')
    twin,=[r for r in actual if iskey(r,dup)]
    reject('encode-balanced-count',[twin if iskey(r,missing) else r for r in actual],
           {'missing':[missing],'duplicate':[dup]})
    cli=target[:-1]+('kodim03',)
    rest=[r for r in actual if not iskey(r,cli)]
    need(any(iskey(r,cli[:-2]+('convert','kodim03')) for r in rest),'direct control')
    reject('cli-only',rest,{'missing':[cli]})
    rest=[r for r in actual if photo_key(r)[:5]!=target[:5]]
    faults=inspect(lock,rest)['issues']
    need(faults=={'missing':sorted(target[:5]+(entry,name) for name in NAMES for entry in ENTRIES)},
         'missing whole group')
    report['missing-combination']=faults
    return report

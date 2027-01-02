#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Only the independent comparison may incorporate replay into gate seven."""
import csv
import json
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from setup import digest,read,put,need
from bundle import matches

SUITES=('origin','static','deployment','series','ivy','matrix','grid','fault','join')


def equal(a,b):
    need(a==b,'canonical result mismatch')


def reject(reason,fn,*args):
    try:
        fn(*args)
    except ValueError as ex:
        need(str(ex)==reason,'rejected for the wrong reason')
        return reason
    raise ValueError('undetected '+reason)


def sign(e,first,replay,dest):
    need(first!=replay and not dest.exists(),'separate signing job required')
    seal=read(e/'seal.json')
    rules=read(e/'rules.json')
    need(seal['sha256']==digest(e/'manifest.json') and seal['rules']==digest(e/'rules.json'),'outer seal')
    outputs={}
    for part in SUITES:
        a=first/part/'report.json'
        b=replay/part/'report.json'
        need(not a.samefile(b),'reused result')
        equal(a.read_bytes(),b.read_bytes())
        outputs[part]={'first':digest(a),'replay':digest(b)}
        if part in ('matrix','grid','fault'):
            for d in (first,replay):
                run=read(d/part/'run.json')
                meta=read(e/part/'seal.json')
                need(run['report']==digest(b) and run['manifest']==meta['sha256'] and
                     run['files']==meta['files'] and not run['network'] and not run['children'],
                     'component isolation')
    raw=read(replay/'join/report.json')
    need(raw['evidence']==seal['sha256'] and raw['rules']==seal['rules'] and raw['components']=={
        k:v['replay'] for k,v in outputs.items() if k!='join'},'reconstruction set')
    need(set(raw['groups'])==set(rules['groups']) and len(raw['groups'])==6,'all six targets')
    changed=read(first/'join/report.json')
    changed['groups']['x86_64-D1']['gates']['execution']['status']='fail'
    controls={'changed_report':reject('canonical result mismatch',equal,changed,raw)}
    key='tools/matrix/planes.py'
    old=e/'series/legacy/compare.py'
    altered={**rules['files'],key:[old.stat().st_size,digest(old)]}
    controls['old_tool']=reject('changed '+key,matches,rules['files'],altered,'changed ')
    missing=rules['files'].copy()
    missing.pop(key)
    controls['absent_tool']=reject('changed '+key,matches,rules['files'],missing,'changed ')
    job='M3-P1-'+seal['sha256'][:12]+'-'+outputs['join']['replay'][:12]
    rows=[]
    gates=[]
    groups={}
    for label,g in sorted(raw['groups'].items()):
        items=g['gates']
        need(len(items)==7 and items['trust']['status']=='pending' and
             items['trust']['evidence']['replay']=='pending' and
             g['compatibility']=='pending' and not g['missing'] and not g['duplicate'] and
             all(v['status']=='pass' for k,v in items.items() if k!='trust'),'provisional judgement')
        items['trust']['status']='pass'
        items['trust']['evidence'].update(replay='identical',job=job)
        m,c,f=[g[k] for k in ['matrix','grid','fault']]
        rule=rules['applies'][label]
        need(m['expected']==m['actual']==rule['webp'] and c['expected']==c['actual']==rule['grid']
             and f['expected']==f['actual']==rule['fault'],'application of frozen counts')
        groups[label]=dict(compatibility='pass',gates=items,models=g['models'],glibc=g['glibc'],S2=g['S2'])
        rows.append([label,g['glibc'],'+'.join(g['models']),m['expected'],m['actual'],m['rollback'],
                     m['hits'],m['bypasses'],c['expected'],c['actual'],c['baseline'],c['rollback'],f['expected'],
                     f['actual'],f['rollback'],f['rust'],f['failures'],f['recovered'],sum(g['series'].values()),
                     0,0,'','pass'])
        for k,v in sorted(items.items()):
            gates.append([label,k,v['status'],json.dumps(v['evidence'],sort_keys=True,ensure_ascii=False)])
    dest.mkdir()
    put(dest/'receipt.json',dict(id=job,manifest=seal['sha256'],rules=seal['rules'],components=outputs,
        first=outputs['join']['first'],replay=outputs['join']['replay'],differences=[],
        counterexamples=controls,verdict='pass',groups=groups,F3=None,formal_scan_count=None))
    for name,head,data in [('groups','group glibc CPUs matrix_expected matrix_observed matrix_rollback F1_hits F1_bypasses grid_expected grid_observed grid_baseline grid_rollback fault_expected fault_observed fault_rollback rust_OOM failures recoveries sequence_requests missing duplicate first_difference status',rows),
                           ('gates','group gate status evidence',gates)]:
        with (dest/(name+'.csv')).open('x',newline='') as out:
            writer=csv.writer(out)
            writer.writerow(head.split())
            writer.writerows(data)
    print(job,'PASS',len(groups),'groups,',len(gates),'gates',flush=True)


if __name__=='__main__':
    sign(*(Path(arg).resolve() for arg in sys.argv[1:]))

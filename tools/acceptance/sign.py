# SPDX-License-Identifier: BSD-3-Clause
"""An external sign-off. Only this process sees both completed reconstructions."""
from copy import deepcopy
from pathlib import Path
import csv
import json
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from combine import canonical,roster,ARCHES,GRADES
from sequence import sha,digest,read,need,reject
from spec import write


def match(first,second):
    for label in sorted(second['groups']):
        for left,right in zip(first['groups'][label]['checks'],second['groups'][label]['checks'],strict=True):
            need(left['status']==right['status'],'status mismatch '+label+'/'+str(right['item']))
    need(first==second,'result mismatch')


def table(path,head,rows):
    with path.open('x',newline='',encoding='utf-8-sig') as fp:
        writer=csv.writer(fp,lineterminator='\n')
        writer.writerow(head)
        writer.writerows(rows)


def compare(e,first,second,dest):
    need(first!=second and not any(dest.iterdir()),'separate review task')
    reports=[]
    checks={}
    for run in [second,first]:
        f=run/'verdict/report.json'
        result=read(f)
        roster(result['groups'])
        need(result['components']==canonical(run/'fresh') and result['rules']==digest(e/'rules.json')
             and result['manifest']==digest(e/'manifest.json') and result['replay']=='pending','job inputs')
        reports.append((digest(f),result))
    (h2,b),(h1,a)=reports
    match(a,b)
    need(h1==h2,'canonical byte mismatch')
    ledger=[]
    summary=[]
    controls=[]
    for arch in ARCHES:
        for grade in GRADES:
            k=arch+'-'+grade
            record=a['groups'][k]
            items=record['checks']
            need([x['item'] for x in items]==list(range(1,8)) and
                 [x['status'] for x in items]==['pass']*6+['pending'] and
                 items[-1]['evidence']['replay']=='pending','initial judgement')
            # One modification only. Do not invoke the outer file digest check.
            wrong=deepcopy(items)
            wrong[4]['status']='fail'
            copy=dict(a,groups=dict(a['groups'],**{k:dict(record,checks=wrong)}))
            refusal=reject('status mismatch '+k+'/5',match,copy,b)
            checks[k]=dict(items=['pass']*7,verdict='pass',rejected=refusal,
                           S2='not needed' if grade=='S1' else 'not applicable')
            for x in items:
                ledger.append([arch,grade,x['item'],x['status'],'pass',
                               json.dumps(x['evidence'],ensure_ascii=False,sort_keys=True,separators=(',',':'))])
            m,c,f=[record[name] for name in ['matrix','grid','fault']]
            summary.append([arch,grade,*['pass']*7,m['expected'],m['actual'],m['hits'],m['bypasses'],
                m['cwebp_controls'] if grade!='S1' else '',c['expected'],c['actual'],c['observed_F1'],
                f['expected'],f['actual'],f['failures'],f['rust'],f['recovered'],m['rollback'],c['rollback'],
                f['rollback'],0,0,0,'pass'])
            def add(section,key,outcome):
                controls.append([arch,grade,section,key,json.dumps(outcome,ensure_ascii=False,sort_keys=True)])
            for name,results in [('matrix',m['negative']),('grid',c['negative']),('origin',a['origins'][arch]['controls']),
                                 ('aggregate',a['controls']),('lineage',a['sources'][arch]['controls'])]:
                for key,val in results.items():
                    add(name,key,val)
            for key,val in m['F0'].items():
                for t in ['rejected','denied']:
                    if val.get(t):
                        add('F0',key,val[t])
            if grade=='S1':
                for ctrl in a['sources'][arch]['static']['controls']:
                    add('static',ctrl,'rejected')
            if grade=='D2':
                for model,env in a['sources'][arch]['machines'].items():
                    add('deployment',model,env['negative'])
                    add('deployment rejection',model,env['tests'])
            for stage,r in f['stages'].items():
                for key,val in r['negative'].items():
                    if key!='common_key':
                        add('fault/'+stage,key,val)
            series=a['sequences'][k]
            for key in ['exit_control','lost_event','wrong_phase']:
                add('series',key,series[key])
            for key,v in series['observed'].items():
                if v.get('controls'):
                    add('sequence',key,v['controls'])
            add('report','flipped pass to fail',refusal)
    for key,val in a['omissions'].items():
        controls.append(['all','roster','coverage',key,json.dumps(val,sort_keys=True)])
    need(all(checks[k]['items']==['pass']*7 for k in checks),'incomplete')
    receipt=dict(id='M2-v0.7-review-'+sha((a['manifest']+h2).encode())[:20],
                 rules=a['rules'],manifest=a['manifest'],first=h1,replay=h2,components=a['components'],
                 differences=[],groups=checks,decision='M2 compatible for the six tested Linux combinations',
                 other_platforms=None,F3=None,formal_scans=None,release=None)
    write(dest/'receipt.json',receipt)
    table(dest/'checks.csv',['arch','grade','item','initial','signed','evidence_before_comparison'],ledger)
    table(dest/'coverage.csv',['arch','grade','upstream','consumer','abi','origin','execution','result','trust',
          'matrix_expected','matrix_actual','F1_hits','F1_bypass','cwebp_F1_including_rollback',
          'grid_expected','grid_actual','grid_F1','fault_expected','fault_actual','failures','rust_alloc',
          'recoveries','rollback_matrix','rollback_grid','rollback_fault','missing','duplicate','differences',
          'verdict'],summary)
    table(dest/'controls.csv',['arch','grade','section','case','observed'],controls)
    print(receipt['id'],h1,h2,len(ledger),'items',len(controls),'control records')


if __name__=='__main__':
    compare(*(Path(p).resolve() for p in sys.argv[1:]))

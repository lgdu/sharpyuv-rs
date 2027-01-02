# SPDX-License-Identifier: BSD-3-Clause
"""Compare only after both isolated passes have exited successfully."""
import csv
from copy import deepcopy
from pathlib import Path
import sys

here=Path(__file__).resolve().parent
sys.path.insert(0,str(here))
from sites import ARCHES, GRADES, need, read, sha, put


def compare(first,second):
    need(first==second,'report mismatch')


def sign(first,second,dst):
    e=here.parent
    a,b=read(first),read(second)
    compare(a,b)
    need(sha(first)==sha(second) and a['replay']=='pending' and a['manifest']==sha(e/'manifest.json')
         and a['approval']==sha(e/'approval.json') and a['F3'] is None,'independent report identity')
    wrong=deepcopy(a)
    wrong['groups']['x86_64-D1']['rows'][0]['function']='fail'
    try:
        compare(wrong,b)
    except ValueError as error:
        need(str(error)=='report mismatch','wrong mismatch reason')
    else:
        raise ValueError('tampered report accepted')
    dst.mkdir()
    result=dict(id='M3-SCAN-'+a['manifest'][:12]+'-'+sha(second)[:12],P0=a['P0'],
                approval=a['approval'],manifest=a['manifest'],first=sha(first),replay=sha(second),
                differences=[],report_control='report mismatch',F3=None,groups={})
    groups=[]
    rows=[]
    negative=[]
    for arch in ARCHES:
        for grade in GRADES:
            label=arch+'-'+grade
            g=b['groups'][label]
            info=dict(group=label,**g['coverage']['observed'])
            info.update({k:g[k] for k in ('calibrations','conversions','passes','bypass','F2','scanner_events')})
            info.update({'passes_'+k:v for k,v in g['distribution'].items()})
            info.update(negatives=len(g['controls']),independent='match')
            groups.append(info)
            result['groups'][label]=info
            for name,msg in sorted(g['controls'].items()):
                negative.append(dict(group=label,control=name,rejection=msg,**{
                    k:g['withdrawn'].get(name,{}).get(k) for k in ('id','pid','function','calls','diagnostic_passes','passes','status')}))
            for row in g['rows']:
                diag=(b['architectures'][arch]['diagnostic'].get(row['sample']) or {})
                rec={k:v for k,v in row.items() if k not in ('formal','output','rgba')}
                rec.update(group=label,diagnostic_iterations=diag.get('iterations'),diagnostic_passes=diag.get('passes'),
                           formal_passes=(row['formal'] or {}).get('passes'),sha256=row['output'][0],
                           rgba=(row['rgba'] or [None])[0])
                rows.append(rec)
    for filename,items in [('groups',groups),('requests',rows),('controls',negative)]:
        with (dst/(filename+'.csv')).open('x',newline='') as f:
            out=csv.DictWriter(f,fieldnames=list(items[0]),lineterminator='\n')
            out.writeheader()
            out.writerows(items)
    put(dst/'receipt.json',result)
    print(result['id'],result['first'],result['replay'],'match')


if __name__=='__main__':
    sign(*(Path(p).resolve() for p in sys.argv[1:]))

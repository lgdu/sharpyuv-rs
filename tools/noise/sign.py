# SPDX-License-Identifier: BSD-3-Clause
import csv
from copy import deepcopy
import sys
from pathlib import Path

here=Path(__file__).resolve().parent
sys.path.insert(0,str(here))
from prepare import RESULT,need,read,sha,put


def match(x,y):
    need(x==y,'report mismatch')


def table(dest,name,rows):
    with (dest/(name+'.csv')).open('x',newline='') as f:
        out=csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator='\n')
        out.writeheader()
        out.writerows(rows)


def sign(first,replay,dst):
    e=here.parent/'evidence' if here.name=='reviewer' else here.parent
    hashes={}
    for file in ('scan/report.json','aa/report.json','aa/f3-lock.json'):
        match((first/file).read_bytes(),(replay/file).read_bytes())
        hashes[file]=dict(first=sha(first/file),replay=sha(replay/file))
    need(hashes['scan/report.json']['replay']==RESULT,'previous scan changed')
    report=read(replay/'aa/report.json')
    need(report['replay']=='pending' and report['manifest']==sha(e/'manifest.json') and
         report['B_timing'] is None,'unsealed result')
    changed=deepcopy(report)
    changed['groups']['x86_64-D1']['gate']['denied']=[]
    try:
        match(changed,report)
    except ValueError as exc:
        need(str(exc)=='report mismatch','bad control')
    else:
        raise ValueError('changed report accepted')
    dst.mkdir()
    tasks=[]
    probes=[]
    cells=[]
    summary=[]
    controls=[]
    for label,r in report['groups'].items():
        for v in r['timed']:
            for row in v['rows'] or [dict(i=0,warm=0,start=v['start'],end=v['end'],size=v['bytes'],tid=v['pid'],lane=0)]:
                tasks.append(dict(group=label,run=v['id'],pid=v['pid'],tid=row['tid'],lane=row['lane'],
                                  index=row['i'],warm=row['warm'],start=row['start'],end=row['end'],
                                  elapsed=row['end']-row['start'],bytes=row['size'],process_rss_kib=v['rss_kib']))
        for binding in r['bindings']:
            probes.append(dict(group=label,**binding))
        for key,reason in r['controls'].items():
            controls.append(dict(group=label,control=key,reason=reason))
        for key,cell in r['cells'].items():
            cells.append(dict(group=label,key=key,threshold_ppm=cell['threshold_ppm'],
                              median_noise_ppm=cell['noise']['median'],min_ppm=cell['noise']['low'],
                              **cell['time_ns'],pairs_ns=cell['pairs_ns']))
        cell=r['cells']['serial/kodim01/warm']
        summary.append(dict(group=label,processes=len(r['timed']),pairs=6,cells=len(r['cells']),
                            primary_noise_median_ppm=cell['noise']['median'],
                            primary_threshold_ppm=cell['threshold_ppm'],bindings=len(r['bindings']),
                            controls=len(r['controls']),replay='match'))
    for name,rows in [('groups',summary),('cells',cells),('requests',tasks),('bindings',probes),('controls',controls)]:
        table(dst,name,rows)
    receipt=dict(id='M3-AA-'+report['manifest'][:12]+'-'+hashes['aa/report.json']['first'][:12],
        manifest=report['manifest'],approval=report['approval'],components=hashes,differences=[],
        review_approval=report.get('review_approval',report['approval']),
        report_control='report mismatch',groups=summary,scan=report['scan'],B_timing=None,
        status='A/A and F3 plan only')
    put(dst/'receipt.json',receipt)
    print(receipt['id'],hashes['aa/report.json']['replay'],'match')


if __name__=='__main__':
    sign(*(Path(p).resolve() for p in sys.argv[1:]))

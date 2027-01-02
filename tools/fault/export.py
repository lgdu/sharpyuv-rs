#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Project only independently reconstructed fields. Empty F2 cells mean unobserved."""
import csv
import json
from pathlib import Path
import sys


def write(folder,name,rows):
    with (folder/name).open('x',newline='') as dst:
        out=csv.DictWriter(dst,fieldnames=list(rows[0]),lineterminator='\n')
        out.writeheader()
        out.writerows(rows)


def flatten(prefix,items):
    for k,v in items.items():
        if k=='common_key':
            continue
        if 'observed' in v:
            yield dict(prefix,test=k,**v)
        else:
            yield from flatten(dict(prefix,category=k),v)


def process(data,folder):
    coverage=[]
    controls=[]
    requests=[]
    failures=[]
    for label,group in sorted(data['groups'].items()):
        for stage,result in sorted(group['stages'].items()):
            for key,(expected,actual) in result['coverage'].items():
                phase,entry,mode=key.split('/')
                coverage.append(dict(group=label,stage=stage,phase=phase,entry=entry,mode=mode,
                                     expected_processes=expected,actual_processes=actual))
            controls.extend(flatten(dict(group=label,stage=stage,category='checks'),result['controls']))
            for job,gate in sorted(result['calibration'].items()):
                for test in gate['controls']:
                    controls.append(dict(group=label,stage=stage,category=job,test=test,
                                         expected='reject',observed='reject'))
    by_id={(r['group'],r['job'],r['id']):r for r in data['requests']}
    for r in data['requests']:
        row={k:r[k] for k in ('group','stage','provider','phase','mode','entry','job','pid','ticks','id')}
        obs=r['proof'] or {}
        row.update(input=r['input'])
        alloc=obs.get('allocation',{})
        intervention=obs.get('treatment') or {}
        row.update(allocator='>'.join(alloc.get('allocator',[])),requested=alloc.get('requested'),
                   malloc_return=alloc.get('malloc'),rust_vector=alloc.get('rust_vector'),
                   action=intervention.get('kind'),before=intervention.get('before'),after=intervention.get('after'))
        row.update({k:obs.get(k) for k in ('with_options','sharp_return','delivered','kernel',
                                           'yuv_allocated','explicit_return','api_return','writer_calls',
                                           'allocation_end','sharp_start','malloc_event','sharp_end','error_event')})
        row['malloc_event']=alloc.get('malloc_event')
        row.update({k:r[k] for k in ('result','error','bytes','output','reference','decoded','trace')})
        requests.append(row)
        if not r['result']:
            nxt=by_id[r['group'],r['job'],3]
            failures.append(dict(row,recovery_pid=nxt['pid'],recovery_result=nxt['result'],
                                 recovery_error=nxt['error'],recovery_bytes=nxt['bytes'],
                                 recovery_sha256=nxt['output'],recovery_A_sha256=nxt['reference']))
    write(folder,'requests.csv',requests)
    write(folder,'failures.csv',failures)
    write(folder,'controls.csv',controls)
    write(folder,'coverage.csv',coverage)


if __name__=='__main__':
    process(json.loads(Path(sys.argv[1]).read_bytes()),Path(sys.argv[2]))

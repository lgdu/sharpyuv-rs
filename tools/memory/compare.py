#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Read completed results in a separate process, then issue a receipt outside both trees."""
import hashlib
import json
from pathlib import Path
import sys


def sha(data):
    return hashlib.sha256(data).hexdigest()


def compare(first,second,dest):
    pairs = {}
    differences = []
    for key in ['report.json','memory.csv','grid.csv','series.csv']:
        one = (first/key).read_bytes()
        two = (second/key).read_bytes()
        pairs[key] = [sha(one),sha(two)]
        if one!=two:
            differences.append(dict(file=key,offset=next((i for i,(a,b) in enumerate(zip(one,two)) if a!=b),
                                                           min(len(one),len(two)))))
    report = json.loads((second/'report.json').read_bytes())
    result = dict(id='M3-ARGB-v0.7-'+pairs['report.json'][1][:20],first=pairs['report.json'][0],
                  replay=pairs['report.json'][1],files=pairs,differences=differences,manifest=report['seal']['manifest'],
                  rules=report['seal']['rules'],builds=report['origins'],scope=report['scope'],
                  counts=dict(memory=len(report['memory']['runs']),grid=len(report['grid']),
                              series=len(report['series']),cli=len(report['cli']),
                              diagnostic=len(report['bands']['diagnostic'])),
                  P0_full=None,F3=None,release=None,formal_scans=None)
    with dest.open('x') as f:
        json.dump(result,f,indent=2,sort_keys=True)
        f.write('\n')
    if differences:
        raise ValueError(differences)
    print(result['id'],result['replay'])


if __name__=='__main__':
    compare(*map(Path,sys.argv[1:]))

#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Audit planned and observed rows independently before the matrix is sealed."""
import sys
from pathlib import Path

e=Path(sys.argv[1]).resolve()
sys.path[:0]=[str(e/'reader'),str(e/'tools/matrix')]
from result import read,HOSTS,ROOTS,audit,observed
from seal import save

lock=audit.load(e)
inputs=read(e/'samples.json')
required=[]
actual=[]
for a in HOSTS:
    b=read(e/a/'build.json')
    for grade in ROOTS:
        label=a+'-'+grade
        jobs=read(e/'expected'/(label+'.json'))
        rows=observed(e,a,grade,b,inputs)
        required.extend(j['case'] for j in jobs if j['case']['scope']=='formal')
        actual.extend(r for r in rows.values() if r['scope']=='formal')
        print(label,len(rows),flush=True)
result=dict(expected=audit.check(lock,required),actual=audit.check(lock,actual),
            omissions=audit.controls(lock,required,actual))
if result['expected']!=result['actual'] or result['expected']!=read(e/'independent.json')['coverage']:
    raise ValueError('unexpected matrix coverage')
save(e/'postflight.json',result)

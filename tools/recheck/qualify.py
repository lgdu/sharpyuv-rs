#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Independently verify the approval snapshot and full matrix before running it."""
import sys
from pathlib import Path
from setup import ARCH, TOOLS, P, read, need, digest, copy, put, inventory
sys.path.insert(0,str(TOOLS/'matrix'))
import audit, identity, observed, result, roster, rules, schedule, freeze


def verify(e):
    initial=read(e/'screen-lock.json')
    for name,v in initial['files'].items():
        need([(e/name).stat().st_size,digest(e/name)]==v,'preflight '+name)
    for k,v in initial['tools'].items():
        need(digest(TOOLS/k)==v,'tool '+k)
    for k,v in initial['binaries'].items():
        need(digest(k)==v,'runtime '+k)
    copy(P/'manifest.json',e/'p1-manifest.json')
    lock=audit.load(e)
    samples=observed.input_checks(e,lock)
    meta={}
    for arch in ARCH:
        b,maps=identity.build(e,arch)
        meta[arch]=dict(inputs=identity.parents(e,arch,b),stats=result.diagnostics(e,arch,samples))
    jobs=[]
    for a in ARCH:
        for g in ('D1','D2','S1'):
            plan=schedule.cases(e,a,g,'formal')
            rows=[j['case'] for j in plan]
            jobs.extend(r for r in rows if r['scope']=='formal')
            for p in ('A','B','rollback') if g!='S1' else ('A','B'):
                for phase in ('F1','F2'):
                    rules.verify_group(g,[j['case'] for j in plan if j['stage']==p and j['phase']==phase],p=='rollback')
    check=audit.check(lock,jobs)
    need(not check['issues'] and len(jobs)==6576,'locked matrix')
    put(e/'independent.json',dict(coverage=check,inputs=meta))
    print('independent',len(jobs),len(check['groups']))


if __name__=='__main__':
    root=Path(sys.argv[1]).resolve()
    e=root/'matrix'
    verify(e)
    if '--check' not in sys.argv:
        for run in (root/'screen-vm').glob('*-??'):
            need(read(run/'vm.json')['started']>read(e/'screen-lock.json')['time'],'time')
        freeze.freeze(e,root/'screen-vm')

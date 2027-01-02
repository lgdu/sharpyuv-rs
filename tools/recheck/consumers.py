#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Rebind the original C objects to P1. Keep both command traces and both maps."""
from pathlib import Path
import sys,subprocess,time
from setup import ARCH, P, TOOLS, HERE, LIB, AR, read, check, copy, digest, need, put, parent

def calibration(d,p,b,bind):
    root,index=parent('p1')
    a=d.name
    src=root/'smoke'/a/p
    dest=d/p
    for k in ('client','link.map','client-link.json','client-inputs.json','client-link.stdout'):
        check(src/k,root,index)
        copy(src/k,dest/k)
    b[p]['client']=obj=bind(dest/'client',b['cwd']+'/upstream/client')
    sys.path.insert(0,str(TOOLS/'static'))
    import s_link
    put(dest/'binding.json',dict(inputs=read(dest/'client-inputs.json'),exe=obj,
        map=digest(dest/'link.map'),selected=s_link.selected((dest/'link.map').read_text(),
        (dest/'client-link.stdout').read_text())))


def prepare(w,task):
    sys.path[:0]=[str(TOOLS/task),str(TOOLS/'d1'),str(TOOLS/'static')]
    import prepare as builder
    from spec import ROOTS,schedule
    grid=task=='grid'
    if grid:
        bind=lambda f,path:builder.bind(f,path,True)
    else:
        import build
        build.WEB_API=builder.WEB_API
        bind=lambda f,path:build.bind(f,path,True,False)
    base,idx=parent(task)
    m=w/'matrix'
    e=w/task
    e.mkdir()
    copy(P/'manifest.json',e/'p1-manifest.json')
    for key in idx:
        if key.startswith(('sources/','parents/')) or key in ('decoder.so','inputs.json','trio.rgba','cases.json',
                                                              'tools/c_client.c','tools/c_grid.py'):
            check(base/key,base,idx)
            copy(base/key,e/key)
    for a in ARCH:
        d=e/a
        for key in idx:
            if not key.startswith(a+'/'):
                continue
            k=key.split('/',1)[1]
            if k.startswith(('A/','B/','parent-d1-candidate','parent-d1-frozen')) or k in (
                'sdk.tar.gz','build.json','used-B.a','lib.rs','D1.json','D2.json','S1.json'):
                continue
            check(base/key,base,idx)
            copy(base/key,e/key)
        check(base/a/'build.json',base,idx)
        b=read(base/a/'build.json')
        copy(m/a/'sdk.tar.gz',d/'sdk.tar.gz')
        for k in ('frozen-selection.json','candidate-build.json','candidate-package.json'):
            copy(m/a/('parent-d1-'+k),d/'parents'/('d1-'+k) if grid else d/('parent-d1-'+k))
        if grid:
            b['sdk']=digest(d/'sdk.tar.gz')
            copy(m/'parents'/a/'runtime.json',d/'parents/runtime.json')
        else:
            copy(m/'parents'/a/'runtime.json',e/'parents'/a/'runtime.json')
            copy(TOOLS.parent/'capi/src/lib.rs',d/'lib.rs')
            copy(TOOLS.parent/'src/engine.rs',d/'engine.rs')
        for p in ('A','B'):
            dest=d/p
            for k in (LIB,AR):
                copy(m/a/p/k,dest/k)
            b[p]['sharp']=bind(dest/LIB,b[p]['sharp']['path'])
            b[p]['archive']=digest(dest/AR)
            copy(dest/AR,d/AR)
            calibration(d,p,b,bind)
            for who in (('assertions','ndebug') if grid else ('direct','webp')):
                key=a+'/A/'+who+'-link.json'
                check(base/key,base,idx)
                cmd=read(base/key)
                args=cmd['argv']
                need(b['compiler']==digest(args[0]),'linker')
                start=time.monotonic_ns()
                run=subprocess.run(args,cwd=d,env=cmd['env'],capture_output=True,check=True)
                if grid:
                    cmd.update(start=start,end=time.monotonic_ns(),status=run.returncode)
                cmd['cwd']=str(d)
                put(dest/(who+'-link.json'),cmd)
                put(dest/(who+'-inputs.json'),{k:digest(d/k) for k in args if k.endswith(('.o','.a'))})
                for stream in ('stdout','stderr'):
                    (dest/(who+'-link.'+stream)).write_bytes(getattr(run,stream))
                (d/args[-1]).rename(dest/who)
                (d/(who+'.map')).rename(dest/(who+'.map'))
                if p=='A':
                    need(digest(dest/who)==idx[a+'/A/'+who][1],'A identity '+who)
                obj=b[p][who]
                b[p][who]=bind(dest/who,obj['path']) if grid else build.bind(dest/who,obj['path'],True,who=='webp')
        (d/AR).rename(d/'used-B.a')
        if not grid:
            for who in ('sharp','direct','webp'):
                builder.rust(d/'B'/(LIB if who=='sharp' else who),b['B'][who],pipeline=True)
        put(d/'build.json',b)
        for g in ROOTS:
            put(d/(g+'.json'),schedule(g,b) if grid else schedule(b,g))


if __name__=='__main__':
    prepare(Path(sys.argv[1]).resolve(),sys.argv[2])

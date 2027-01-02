# SPDX-License-Identifier: BSD-3-Clause
"""Independent §6 roster. No dependency on the scheduler or previous pass flags."""
from collections import Counter
import struct
import zlib
from sites import need,read,sha
from negative import reject
from result import diagnostics

FIXTURES={'scan1':(39,31,2,3,1),'scan2':(11,7,3,4,2),'scan3':(22,18,1,3,3)}
BYPASS={'explicit','encode','cwebp'}


def inputs(e,arch):
    samples=read(e/'samples.json')
    authority=read(e/'roster.json')
    diag=diagnostics(e,arch,samples)
    path=e/'diagnostic'/arch
    cmd=read(path/'command.json')
    freeze=read(e/'freeze.json')
    need(cmd['rustc']==freeze['binaries'][cmd['argv'][0]] and cmd['lib']==sha(path/'libsharpyuv.rlib')
         and '--target='+arch+'-unknown-linux-gnu' in cmd['argv'],'diagnostic toolchain')
    need(len((path/'stats.csv').read_text().splitlines())==3,'Stats row count')
    for name,(w,h,seed,iters,passes) in FIXTURES.items():
        r=diag[name]
        need((r['seed'],r['pattern'],r['iterations'],r['passes'])==(seed,seed%4,iters,passes),
             'diagnostic calibration identity')
        r.update(arithmetic='Native',stats=sha(path/'stats.csv'),command=sha(path/'command.json'),
                 id=arch+'/diagnostic/'+name)
    for name,(w,h,*_) in {**FIXTURES,'4x2':(4,2),'kodim01':(768,512)}.items():
        meta=samples[name]
        rgba=e/'inputs'/(name+'.rgba')
        png=e/'inputs'/(name+'.png')
        raw=rgba.read_bytes()
        data=png.read_bytes()
        need(meta['width']==w and meta['height']==h and len(raw)==4*w*h and raw[3::4]==b'\xff'*(w*h)
             and sha(png)==meta['png'] and sha(rgba)==meta['rgba'],'source pixels')
        size=int.from_bytes(data[33:37],'big')
        need(data[16:29]==struct.pack('>IIBBBBB',w,h,8,6,0,0,0) and data[37:41]==b'IDAT' and
             zlib.decompress(data[41:41+size])==b''.join(b'\x00'+raw[i:i+4*w] for i in range(0,len(raw),4*w)),
             'PNG pixels')
        if name=='kodim01':
            photo=authority['photos'][name]
            need(photo['source']==sha(e/'photos/kodim01.png') and photo['rgba']==meta['rgba'],'photo')
    return diag


def key(stage,row):
    return (stage,row['phase'],row['sample'],row['entry'])


def wanted(grade):
    entries={'convert','options','explicit','encode'}
    if grade!='S1':
        entries.add('cwebp')
    stress={(sample,k) for sample in FIXTURES for k in entries}
    full=stress|{('4x2',k) for k in entries & BYPASS}|{('kodim01','encode')}
    return ({('cal','F1',*s) for s in stress} |
            {('B',phase,*s) for phase in ['F1','F2'] for s in full} |
            {('overlap','F1',sample,'encode') for sample in ('scan2','scan3')})


def cover(g,rows):
    expected=wanted(g)
    actual=Counter(rows)
    missing=sorted(expected-actual.keys())
    extra=sorted(actual.keys()-expected)
    duplicate=sorted(k for k,v in actual.items() if v!=1)
    need(not (missing or extra or duplicate),f'coverage missing={missing} extra={extra} duplicate={duplicate}')
    return dict(expected=len(expected),actual=len(rows),missing=missing,extra=extra,duplicate=duplicate)


def both(g,planned,actual):
    return dict(schedule=cover(g,planned),observed=cover(g,actual))


def audit(g,planned,actual,negative):
    report=both(g,planned,actual)
    drop=('B','F1','scan3','encode')
    reject(negative,'common omission',f'coverage missing={[drop]} extra=[] duplicate=[]',
           both,g,[k for k in planned if k!=drop],[k for k in actual if k!=drop])
    reject(negative,'duplicate request',f'coverage missing=[] extra=[] duplicate={[drop]}',
           cover,g,actual+[drop])
    return report

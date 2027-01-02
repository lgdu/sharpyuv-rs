# SPDX-License-Identifier: BSD-3-Clause
"""Exercise the actual validators on single-defect copies."""
from copy import deepcopy
import json
from pathlib import Path
from events import pair,check_calls,capture,s_link
from identity import WEB,source
from observed import associate
from planes import compare,need
from roster import sha
from rules import verify_group
from screen import read

def reject(result,name,why,fn,*args):
    try:
        fn(*args)
    except ValueError as ex:
        need(str(ex)==why,f'{name} unexpected rejection {ex}')
        result[name]=str(ex)
        return
    raise ValueError('accepted '+name)

def stamp(data,reference):
    need(sha(data)==reference,'tool identity')

def same_report(first,second):
    need(first==second,'report mismatch')

def flip(raw,i):
    return raw[:i]+bytes([raw[i]^1])+raw[i+1:]

def controls(e,arch,grade,b,maps,all_jobs):
    run=e/'raw'/(arch+'-'+grade)
    static=grade=='S1'
    damage={}
    def pick(sample,entry,mode='main',stage='B',phase='F1'):
        job,=[j for j in all_jobs if j['stage']==stage and j['phase']==phase
              and (j['case']['sample'],j['case']['entry'],j['case']['config'],j['case']['repeat'])
              ==(sample,entry,mode,1)]
        path=run/job['id']
        trace=read(path/'trace.json')
        tree=read(run/(stage+'-'+phase+'.json'))['before']
        client=json.loads((path/'stdout').read_bytes() or b'{}')
        c=job['case']
        who=c['consumer']
        syms=source(trace,b,arch,grade,stage,who,tree)
        link=e/arch/stage/(who+'.map') if static else None
        pairs,events=pair(trace,syms,phase,link)
        receipt=read(path/'receipt.json')
        blob=(e/'blobs'/receipt['output'][0]).read_bytes()
        return c,trace,pairs,events,client,blob,syms,link,tree,receipt,path
    def fail(label,why,fn,*args):
        reject(damage,label,why,fn,*args)
    rows=[j['case'] for j in all_jobs if j['stage']=='B' and j['phase']=='F1']
    fail('duplicated-id','request set',verify_group,grade,rows+[rows[0]])
    c,t,p,v,client,data,s,link,tree,r,path=pick('5x5','encode')
    broken=deepcopy(t)
    broken['events'].pop()
    broken['event_count']-=1
    fail('dropped-return','missing return',pair,broken,s,'F1',link)
    leaked=deepcopy(t)
    leaked['changes'].pop()
    fail('unclosed-binding','effective probe list',pair,leaked,s,'F1',link)
    fail('changed-bitstream','WebP byte 16',compare,c,data,flip(data,16))
    fail('empty-bitstream','empty WebP',compare,c,data,b'')
    rgba=(e/'blobs'/r['rgba'][0]).read_bytes()
    fail('changed-RGBA','decoded RGBA',rgba_same,rgba,flip(rgba,0))
    old=pick('5x5','encode',stage='A',phase='F2')
    fail('A-at-B-path','wrong executable' if static else 'wrong SharpYUV',source,
         old[1],b,arch,grade,'B','webp',old[8])
    stale=next(sym for sym in old[6] if sym['fn']=='SharpYuvConvert')
    swapped=[stale if item['fn']==stale['fn'] else item for item in s]
    fail('stale-offset','incomplete conversion coverage',pair,t,swapped,'F1',link)
    if static:
        fail('missing-WebP-member','missing WebP origin',s_link.sources,'webp',
             [m for m in maps['B-webp']['members'] if not m.startswith('libwebp.a')])
    else:
        absent=deepcopy(t)
        del absent['maps']['files'][b['shared'][WEB]['path']]
        fail('missing-WebP-mapping','missing WebP mapping',source,absent,b,arch,grade,'B','webp',tree)
    direct=pick('5x5','convert')
    fail('wrong-consumer','wrong consumer',source,direct[1],b,arch,grade,'B','webp',direct[8])
    fail('writer-swap','request association',associate,t,direct[9],path)
    wrong=pick('5x5','convert','bt601')
    fail('wrong-matrix-result','Y [1, 2]',compare,direct[0],direct[5],wrong[5])
    for i,offset in [('Y',0),('U',65),('V',98),('padding',5)]:
        reason='padding Y' if i=='padding' else i+' [0, 0]'
        fail('changed-'+i,reason,compare,direct[0],direct[5],flip(direct[5],offset))
    fail('truncated-plane','truncated V',compare,direct[0],direct[5],direct[5][:-1])
    a=pick('gradient','explicit')
    fail('changed-alpha','A [0, 0]',compare,a[0],a[5],flip(a[5],33*19+2*17*10))
    changes=[('4x2','convert','main'),('4x2','encode','main'),('5x5','encode','ready'),('5x5','encode','off')]
    if not static:
        changes.append(('5x5','cwebp','noasm'))
    for name,entry,config in changes:
        x=pick(name,entry,config)
        fail('false-'+name+'-'+entry+'-'+config,'conversion count',check_calls,dict(x[0],hit=1-x[0]['hit']),*x[1:5])
    wrong_path=deepcopy(v)
    k=next(item for item in wrong_path if item['kind']=='kernel')
    k['fn']='SharpYuvUpdateY_C'
    fail('wrong-kernel',"dispatch ['C'] expected "+('NEON' if arch=='aarch64' else 'AVX2'),
         check_calls,c,t,p,wrong_path,client)
    return damage

def rgba_same(a,b):
    need(a==b,'decoded RGBA')

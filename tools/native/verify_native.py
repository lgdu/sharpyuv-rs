# SPDX-License-Identifier: BSD-3-Clause
"""Native functional gate, also rerun from the offline raw archive."""
import ctypes
from collections import Counter
from copy import deepcopy
import hashlib
import json
from itertools import groupby
from pathlib import Path
import sys
import zlib

e=Path(sys.argv[1]).resolve()
pre=e/'pre'
sys.path[:0]=[str(pre/p) for p in ['native','noise','scan/scans','scan/tools/matrix']]
from prepare_native import read,sha,need,put,files,GRADES,LOCK,NOISE,F3
import events
import protocol as pr
import identity
import roster
from planes import discriminate

cfg=read(e/'approval.json')
a=cfg['architecture']
b=read(pre/'build.json')
photos={p['name']:p for p in read(pre/'lock.json')['historical']['samples'] if p.get('photo')}
dims={n:(int(p['width']),int(p['height'])) for n,p in photos.items()}
dims.update(zip(pr.NAMES,pr.SHAPES))
old_sequence=pr.sequence
decoder=None
decoded={}
index={}
bindings=[]
profiles=[]
f1links={}
static={}


def unpack(path):
    return json.loads(zlib.decompress(path.read_bytes()))


def seq(mode):
    if mode.startswith('photo_'):
        return [(3,1,0),(3,0,0)]
    return old_sequence(mode)


pr.sequence=seq
for name in roster.NAMES:
    if name not in pr.NAMES:
        pr.NAMES.append(name)
        pr.SHAPES.append(dims[name])


def setup():
    global decoder
    need(sha(pre/'lock.json')==LOCK and sha(pre/'noise-manifest.json')==NOISE and
         sha(pre/'f3-manifest.json')==F3,'ancestor drift')
    need(cfg['inputs']==files(pre),'preflight change')
    need(list(photos)==roster.NAMES and len(photos)==26,'photo coverage')
    for n,p in photos.items():
        for ext in ('png','rgba'):
            need(sha(pre/'inputs'/(n+'.'+ext))==p['photo'][ext],'input drift '+n)
    manifest=read(pre/'noise-manifest.json')
    manifest['harness/matrix/batch.py']=read(pre/'f3-manifest.json')['harness/matrix/batch.py']
    for name,meta in cfg['inputs'].items():
        if name in manifest:
            need(meta==manifest[name],'prior artifact drift '+name)
    need(sha(pre/a/'sdk.tar.gz')==read(pre/'lock.json')['sdk'][a]['sdk'],'SDK drift')
    for who in ('webp','direct','photo'):
        base=pre/('photo' if who=='photo' else a)
        key='webp' if who=='photo' else who
        data=deepcopy(b)
        for side in ('shared','A','B'):
            data[side][key]=b[side][who]
            identity.elf(base,base/('' if side=='shared' else side)/key,data[side][key],a)
            if side!='shared':
                static[who,side]=identity.static_sources(base,data,side,key)
    lib=pre/'install/lib/libwebpdecoder.so.3.2.0'
    expected=read(pre/'scan/parents'/a/'d1.json')['dynamic']['lib/libwebpdecoder.so.3.2.0']
    need([lib.stat().st_size,sha(lib)]==expected,'decoder identity')
    decoder=ctypes.CDLL(str(lib))


def population(g):
    return ['serial','duo','rgb','bgra','pad']+['photo_'+x for x in roster.NAMES]+(
        [] if g=='S1' else ['scan1','scan2','scan3',*roster.NAMES])


def coverage(g,block,jobs):
    required=population(g)
    if block=='functional':
        controls=[j for j in read(pre/'expected'/(a+'-'+g+'.json')) if j['stage']=='F0']
        need(len(controls)==(9 if g=='S1' else 16),'F0 population')
        keys=[j['id'] for j in controls]
        for side in 'AB':
            for phase in ('F1','F2'):
                keys.extend(side+'-'+phase+'-'+m for m in required)
        keys+=['post-F1-gate','post-F2-serial']+['return-F2-'+m for m in required]
    else:
        keys=[]
        for fam in ('legacy','corpus'):
            for i in range(6):
                for slot in ('LR' if i%2==0 else 'RL'):
                    keys.extend(block+'-'+fam+str(i)+slot+'-'+m for m in
                                (required[:5] if fam=='legacy' else required[5:]))
    actual=[j['id'] for j in jobs]
    need(Counter(keys)==Counter(actual) and len(set(actual))==len(actual),'population mismatch')
    return len(keys)


def meta(g,block):
    base=e/'raw'/block/g
    jobs=read(pre/'jobs'/g/(block+'.json'))
    coverage(g,block,jobs)
    run=read(base/'session.json')
    done=read(base/'exit.json')
    need(set(x.stem for x in base.glob('*.z'))=={j['id'] for j in jobs},'missing raw run')
    need(not run['status'] and run['pid']==done['session'] and run['start']<done['ns']<run['stop'],
         'GDB execution')
    pr.empty(done['state'])
    identity.ROOTS[g]=run['root']
    last=run['start']
    old=None
    for (stage,phase),items in groupby(jobs,lambda j:(j['stage'],j['phase'])):
        items=list(items)
        snap=unpack(base/(stage+'-'+phase+'.stage'))
        p=items[0]['case']['provider']
        need(snap['provider']==p and snap['session']==run['pid'] and snap['root']==run['root'] and
             [j['id'] for j in items]==snap['ids'] and last<snap['admit']['ns']<=snap['start']
             <snap['stop']<=snap['released']['ns']<done['ns'],'phase interval')
        for field in ('admit','released'):
            pr.empty(snap[field])
        need(snap['before']==snap['after'] and 'set sysroot '+run['root'] in run['cmd'] and
             'set exec-wrapper '+run['env']['NATIVE_DIR']+'/pre/'+a+'/enter '+run['root']+' '+b['cwd']
             in run['cmd'],'root linkage')
        tree=snap['before']
        if stage!='F0':
            for key in ('direct','webp','photo'):
                prog=b[p if g=='S1' else 'shared'][key]
                need(tree[prog['path']]['sha256']==prog['sha256'],'consumer installation')
            if g!='S1':
                lib=b[p]['sharp']
                need(tree[lib['path']]['sha256']==lib['sha256'],'candidate image')
                for name in ('cwebp',identity.WEB):
                    item=b['shared'][name]
                    need(tree[item['path']]['sha256']==item['sha256'],'WebP changed')
                libdir=b['cwd']+'/dynamic/lib/'
                for sym,target in [('libsharpyuv.so','libsharpyuv.so.0'),('libsharpyuv.so.0',identity.SHARP)]:
                    need(tree[libdir+sym]==dict(link=target),'SONAME')
            if g=='D2':
                need(all(k.startswith(('/lib','/usr/lib/',b['cwd']+'/')) and
                         not k.endswith(('.pc','.a','.py','.h')) for k in tree),'D2 layout')
            if old:
                prior,prev=old
                changed={k for k in tree.keys()|prior.keys() if tree.get(k)!=prior.get(k)}
                allowed=set() if prev==p else {b[p][x]['path'] for x in
                    (('photo','webp','direct') if g=='S1' else ('sharp',))}
                need(changed==allowed,'other file changed')
            old=tree,p
        cursor=snap['start']
        for j in items:
            uid=j['id']
            case=j['case']
            info=unpack(base/(uid+'.z'))
            need(case['provider']==p and j['exe']==tree[j['argv'][0]]['sha256'] and info['id']==uid,
                 'executable identity')
            if stage!='F0':
                for name in case['files']:
                    need(tree[b['cwd']+'/inputs/'+name]['sha256']==sha(pre/'inputs'/name),'installed input')
                need(not info['stderr'],'unexpected stderr')
            entry=info.get('trace',info.get('timer'))
            begin=entry['start'] if 'trace' in info else info.get('rejected',[entry])[0]['before']['ns'] if info.get('rejected') else entry['before']['ns']
            stop=entry['finish'] if 'trace' in info else entry['after']['ns']
            need(cursor<begin<stop<snap['stop'] and entry['session']==run['pid'] and entry['id']==uid
                 and entry['backend']=='16.3' and entry['clock']=='CLOCK_MONOTONIC' and not entry['exit'],
                 'execution interval')
            cursor=stop
            yield j,info,tree,snap
        last=snap['released']['ns']


def verify_rows(j,info,pid,timed):
    mode=j['mode']
    rows=[json.loads(x) for x in info['stdout'].splitlines()]
    if mode.startswith('photo_'):
        n=mode[6:]
        pr.SHAPES[3]=dims[n]
        try:
            need(all(r['lane']==r['cpu']==j['cpu'] for r in rows),'photo CPU')
            pr.validate_rows([dict(r,lane=0,cpu=0) for r in rows],mode,pid)
        finally:
            pr.SHAPES[3]=dims['kodim01']
    else:
        pr.validate_rows(rows,mode,pid)
    if not timed:
        need(all(not r['start'] and not r['end'] for r in rows),'timer in functional')
    return rows


def output(j,info,rows,materialize):
    mode=j['mode']
    digest=info['output']
    data=(e/'raw/blobs'/digest).read_bytes()
    need(len(data)==info['bytes'] and hashlib.sha256(data).hexdigest()==digest,'output drift')
    pos=0
    lengths=[]
    for i,(k,warm,lane) in enumerate(seq(mode)):
        n=mode[6:] if mode.startswith('photo_') else pr.NAMES[k]
        length=rows[i]['size'] if rows else len(data)
        chunk=data[pos:pos+length]
        need(length>0 and len(chunk)==length,'invalid bytes')
        pos+=length
        key=hashlib.sha256(chunk).hexdigest()
        if key not in decoded:
            w,h=dims[n]
            if mode in pr.DIRECT:
                cw,ch=(w+1)//2,(h+1)//2
                need(length==(w+8)*h+2*(cw+8)*ch,'direct size')
                off=0
                for cols,lines in ((w,h),(cw,ch),(cw,ch)):
                    for y in range(lines):
                        need(chunk[off+cols:off+cols+8]==b'\xa5'*8,'padding modified')
                        off+=cols+8
                decoded[key]=None
            else:
                raw=roster.decode(chunk,w,h,decoder)
                h0=hashlib.sha256(raw).hexdigest()
                f=e/'raw/blobs'/h0
                if materialize and not f.exists():
                    f.write_bytes(raw)
                need(f.read_bytes()==raw,'decode evidence')
                decoded[key]=h0
        lengths.append([length,key,decoded[key]])
    need(pos==len(data),'trailing output')
    return lengths


def f0(j,info,tree):
    t=info['trace']
    static_case=j['case']['grade']=='S1'
    ctrl=j['case']['consumer']=='client'
    syms=read(pre/a/'F0-symbols.json') if static_case else list(b['A']['sharp']['symbols'])
    if not ctrl:
        syms+=b['shared'][identity.WEB]['symbols']
    omit=j.get('omit','')
    link=pre/'scan'/a/'F0-link.map' if static_case else None
    pairs,ev=events.pair(t,syms,'F1',link,omit)
    raw=(e/'raw/blobs'/info['output']).read_bytes()
    need(hashlib.sha256(raw).hexdigest()==info['output'] and len(raw)==info['bytes'],'calibration bytes')
    for k,v in t['maps']['files'].items():
        need(tree[k]['sha256']==v['sha256'] and tree[k]['inode']==v['inode'],'F0 image')
    if ctrl:
        mode=j['case']['sample']
        client=info['stdout'].encode()
        result=events.cal.validate(mode,client,raw,ev,a=='aarch64')
        neg=events.cal.negatives(mode,client,raw,ev,a=='aarch64')
        if omit:
            need([x['allowed'] for x in t['states'] if x['label'].startswith('deny-')]==[False,False],
                 'residual calibration')
        return dict(mode=mode,result=result,negative=neg)
    if omit:
        need(raw and not pairs.get(events.cal.CONVERT),'F0 omission')
        return dict(rejected=omit)
    return events.check_calls(j['case'],t,pairs,ev,{})


def functional(g,materialize=False):
    control={}
    refs={}
    refs_by_request={}
    stats={}
    for j,info,tree,snap in meta(g,'functional'):
        t=info['trace']
        uid=j['id']
        need(t['argv']==j['argv'] and t['maps']['files'][t['exe']]['sha256']==j['exe'],'functional command')
        bindings.extend(dict(row,grade=g) for row in pr.ledger(t))
        if j['stage']=='F0':
            control[uid]=f0(j,info,tree)
            continue
        c=j['case']
        who,p,mode=c['consumer'],c['provider'],j['mode']
        rows=verify_rows(j,info,t['pid'],False)
        symbols=identity.source(t,b,a,g,p,who,tree)
        link=(pre/'photo'/p/'webp.map' if who=='photo' else pre/a/p/(who+'.map')) if g=='S1' else None
        markers=j.get('sites',[])
        pairs,ev=events.pair(t,symbols+markers,j['phase'],link,j.get('omit',''))
        images={k:v['sha256'] for k,v in t['maps']['files'].items()}
        record=refs.setdefault(mode,dict(output=info['output'],images={}))
        need(record['output']==info['output'] and record['images'].setdefault(p,images)==images,'F1/F2 mismatch')
        packets=output(j,info,rows,materialize)
        need(refs_by_request.setdefault(mode,packets)==packets,'request drift')
        calls=None
        if j['phase']=='F1':
            if who=='photo':
                pr.SHAPES[3]=dims[c['sample']]
            try:
                kernel,calls=pr.verify_calls(t,mode,rows,pairs,ev,p)
            finally:
                pr.SHAPES[3]=dims['kodim01']
            if markers:
                need(markers==read(pre/a/'sites.json')['webp' if g=='S1' else 'sharp']['sites'],'scan probe drift')
                control['scan']=pr.residue(t,markers,pairs[events.cal.CONVERT][0],pairs[events.cal.OPTIONS][0])
            if mode!='duo' and not markers:
                for i,(start,end) in enumerate(pairs[events.cal.CONVERT]):
                    conv=end['cpu_ns']-start['cpu_ns']
                    enc=None
                    if who!='direct':
                        x,y=pairs['WebPEncode'][i]
                        enc=y['cpu_ns']-x['cpu_ns']
                        need(0<conv<enc,'profile interval')
                    profiles.append(dict(grade=g,id=uid,mode=mode,provider=p,index=i,
                                         warm=seq(mode)[i][1],conversion_cpu_ns=conv,encode_cpu_ns=enc))
        f1links[g,p,mode,j['phase']]=uid if j['stage'] in ('A','B') else f1links.get((g,p,mode,j['phase']))
        stats[uid]=[len(packets),calls,info['output']]
    need(refs==read(e/'raw/functional'/g/'reference.json') and 'scan' in control,'functional reference')
    for m in population(g):
        for p in 'AB':
            for phase in ('F1','F2'):
                need(f1links[g,p,m,phase]==p+'-'+phase+'-'+m,'missing function reference')
    return dict(calibration=control,refs=refs,records=stats)


def gate(materialize=False):
    setup()
    result={}
    for g in GRADES:
        result[g]=functional(g,materialize)
        print(g,'functional',len(result[g]['records']),flush=True)
    return dict(approval=sha(e/'approval.json'),groups=result,bindings=len(bindings))


if __name__=='__main__':
    data=gate(True)
    put(e/'functional.json',data)
    (e/'functional.json').chmod(0o444)

#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Archive inventories and three isolated failures derived from the S1 encoder."""
import re
import sys
import time
import subprocess
import shutil
from pathlib import Path
from setup import ARCH,TOOLS,W,AR,need,copy,put,digest,read,inventory
sys.path[:0]=[str(TOOLS/k) for k in ('static','d1','matrix')]
import s_link as link
import identity


def execute(folder,argv,env,prefix):
    t=time.time_ns()
    proc=subprocess.run(argv,env=env,cwd=folder,capture_output=True)
    put(folder/(prefix+'.json'),dict(start=t,end=time.time_ns(),env=env,argv=argv,status=proc.returncode,
                                   cwd=str(folder)))
    for key in ('stdout','stderr'):
        (folder/(prefix+'.'+key)).write_bytes(getattr(proc,key))


def acquire(w):
    base=w/'static'
    base.mkdir()
    tools=[shutil.which(k) for k in ('ar','nm','readelf','ld','qemu-aarch64','cc')]
    tools.extend(['/workspace/arch/armcc','/workspace/arch/host/usr/bin/aarch64-linux-gnu-gcc-14'])
    put(base/'lock.json',dict(tools={k:digest(k) for k in tools},collector=digest(__file__),
        verifier=digest(link.__file__),time=time.time_ns(),commands={
            a:read(w/'matrix'/a/'B/webp-link.json') for a in ARCH},
        inputs={a:read(w/'matrix'/a/'B/webp-inputs.json') for a in ARCH},
        cases=['missing','omitted','wrong','mapping','one byte']))
    for a in ARCH:
        m=w/'matrix'/a
        d=base/a
        (d/'inputs').mkdir(parents=True)
        for name,f in [('webp',m/'libwebp.a'),('A',m/'A'/AR),('B',m/'B'/AR)]:
            copy(f,d/'link'/f.name)
            link.record_archive(d,name,f.name)
        for who in ['webp','direct']:
            for p in ['A','B']:
                path=m/p/who
                execute(d,['nm','-gP',str(path)],link.ENV,p+'-'+who)
                execute(d,['readelf','-WdsV',str(path)],link.ENV,p+'-'+who+'-symbols')
            damaged=bytearray((m/'B'/who).read_bytes())
            damaged[-1]^=1
            (d/(who+'.damaged')).write_bytes(damaged)
        command=read(m/'B/webp-link.json')
        for case in ['missing','omitted','wrong']:
            folder=d/case
            args=command['argv'].copy()
            for key in ['webp.o','libwebp.a']:
                copy(m/key,folder/key)
            if case=='omitted':
                args.remove(AR)
            if case=='wrong':
                copy(m/'A'/AR,folder/AR)
            put(folder/'before.json',inventory(folder))
            execute(folder,args,command['env'],'link')
            if case=='wrong':
                runner=[] if a=='x86_64' else [shutil.which('qemu-aarch64'),'-cpu','cortex-a72',
                                             '-L','/workspace/arch/guest','-U','LD_LIBRARY_PATH']
                for key,exe in [('wrong','./swebp'),('good',str(m/'B/webp'))]:
                    execute(folder,runner+[exe,'encode','main','5','5',str(w/'matrix/inputs/5x5.rgba'),
                            key+'.webp'],command['env'],key)
    print('captured',digest(base/'lock.json'),flush=True)


def rejected(reason,fn,*args):
    try:
        fn(*args)
    except (ValueError,RuntimeError) as ex:
        need(str(ex)==reason,'unexpected rejection '+str(ex))
        return str(ex)
    raise ValueError('control missed '+reason)


def review(w,a):
    m=w/'matrix'/a
    d=w/'static'/a
    lock=read(d.parent/'lock.json')
    need(lock['collector']==digest(__file__) and lock['verifier']==digest(link.__file__),'static rules')
    b=read(m/'build.json')
    cmd=read(m/'B/webp-link.json')
    need(cmd==lock['commands'][a]==read(m/'A/webp-link.json') and
         read(m/'B/webp-inputs.json')==lock['inputs'][a] and b['compiler']==lock['tools'][cmd['argv'][0]],
         'formal S1 inputs')
    parts={}
    for tag,name in [('webp','libwebp.a'),('A',AR),('B',AR)]:
        expected=digest(m/name if tag=='webp' else m/tag/name)
        parts[tag]=link.archive(d,tag,name,expected)
        for tool in ('ar','nm','symbols'):
            need(read(d/'inputs'/tag/(tool+'.json'))['status']==0,'member inventory')
    refs=sorted((k,n,t) for k,s in parts['webp'].items() for n,t in s.items() if n.startswith('SharpYuv'))
    need(refs==sorted((link.CSP,n,'U') for n in link.IMPORTS),'WebP archive references')
    groups={p:link.symbol_groups(v) for p,v in parts.items()}
    for p in ('A','B'):
        for name in link.capture.API:
            need([s[name] for s in parts[p].values() if s.get(name) in ('T','W','V')]==['T'],'provider '+name)
    controls={}
    clients={}
    for who in ('webp','direct'):
        final={}
        for p in ('A','B'):
            key=p+'-'+who
            for suffix in ('','-symbols'):
                task=read(d/(key+suffix+'.json'))
                need(not task['status'] and task['start']>lock['time'] and
                     task['argv'][-1]==cmd['cwd']+'/'+p+'/'+who,'final symbol inventory')
            targets=identity.static_sources(m,b,p,who)
            need(all(k in parts[p] or k in parts['webp'] for k in targets['members']),'member roster')
            so=re.findall(r'Shared library: \[(.+?)\]',(d/(key+'-symbols.stdout')).read_text())
            need(so and not any('libwebp' in n or 'libsharpyuv' in n for n in so),'dynamic dependency')
            final[p]=dict(symbols=link.symbol_groups({who:{n:t for n,t,*_ in
                    (line.split() for line in (d/(key+'.stdout')).read_text().splitlines())}}),
                    dependencies=so,link=targets)
        proof=dict(id='B/'+who,map=final['B']['link']['map'],exe={'sha256':digest(m/'B'/who)})
        base=[proof,'B',who,m/'B'/who]
        correct=m/'B'/(who+'.map')
        wrong=m/'A'/(who+'.map')
        link.association(*base,correct)
        need(digest(wrong)!=digest(correct),'distinct maps')
        controls[who+'-map']=rejected('wrong link map',link.association,*base,wrong)
        changed=d/(who+'.damaged')
        need(sum(x!=y for x,y in zip(changed.read_bytes(),(m/'B'/who).read_bytes(),strict=True))==1,
             'exactly one byte')
        controls[who+'-byte']=rejected('nonidentical link copy',link.association,*base,correct,changed)
        clients[who]=dict(delta=link.delta(*(final[p].pop('symbols') for p in ('A','B'))),links=final,
                           command=read(m/'B'/(who+'-link.json')))
    for case in ['missing','omitted','wrong']:
        f=d/case
        before=read(f/'before.json')
        task=read(f/'link.json')
        args=cmd['argv'].copy()
        if case=='omitted':
            args.remove(AR)
        need(set(before)=={'libwebp.a','webp.o'}|({AR} if case=='wrong' else set()) and
             all(digest(f/k)==v[1]==digest(m/'A'/k if k==AR else m/k) for k,v in before.items())
             and task['argv']==args and task['env']==cmd['env'] and task['start']>lock['time'] and
             (AR in before)==(f/AR).exists(),'control isolation')
        err=(f/'link.stderr').read_text()
        if case=='missing':
            need(task['status'] and 'cannot find libsharpyuv.a' in err and 'undefined reference' not in err,
                 'missing path')
            controls[case]='cannot find libsharpyuv.a'
        elif case=='omitted':
            missing=re.findall(r'undefined reference to .(\w+).',err)
            need(task['status'] and set(missing)==link.IMPORTS and 'cannot find' not in err
                 and 'multiple definition' not in err,'symbol dependency')
            controls[case]=sorted(missing)
        else:
            need(not task['status'] and digest(f/'swebp')==digest(m/'A/webp')!=digest(m/'B/webp')
                 and all(not read(f/(n+'.json'))['status'] for n in ['wrong','good']),'wrong link success')
            data=(f/'wrong.webp').read_bytes()
            need(data== (f/'good.webp').read_bytes() and data[0:4]==b'RIFF' and data[8:12]==b'WEBP'
                 and int.from_bytes(data[4:8],'little')+8==len(data)>12,'wrong encode control')
            controls[case]=rejected('wrong executable',link.association,
                dict(id='B/webp',map=digest(m/'B/webp.map'),exe={'sha256':digest(m/'B/webp')}),
                'B','webp',f/'swebp',m/'B/webp.map')
    return dict(grade='S1',clients=clients,controls=controls,imports=refs,
                archive_delta=link.delta(groups['A'],groups['B']),members={k:len(v) for k,v in parts.items()},
                collisions={p:sorted(groups[p]['strong']&groups['webp']['strong']) for p in ('A','B')})


if __name__=='__main__':
    w=Path(sys.argv[1]).resolve()
    if sys.argv[2]=='acquire':
        acquire(w)
    for a in ARCH:
        print(a,review(w,a)['controls'])

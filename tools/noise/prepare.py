# SPDX-License-Identifier: BSD-3-Clause
"""Build only external clients. All libraries come from the preceding signed capture."""
from pathlib import Path
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time

HERE=Path(__file__).resolve().parent
SCAN='1d6ade3b6fad5a994eb2988d74ed450eb67ff8ac909efbb87d6dc53b72b17210'
RECEIPT='e703c1dee3fe94fc450ec1d54bfac9848c95ac010f40956bce5aedc16abc0d44'
RESULT='45e20431c858fc3d605fe869b9eaf7a45aad233a86ad910365c971cd8d83ec3c'
ARCH=('x86_64','aarch64')
GRADES=('D1','D2','S1')
SAMPLES=['scan1','scan2','scan3','kodim01']
MODES=['serial','duo','rgb','bgra','pad']
ROOT=Path('/workspace')


def need(ok,why):
    if not ok:
        raise ValueError(why)


def read(p):
    return json.loads(p.read_bytes())


def sha(p):
    with p.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()


def put(path,x):
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('x') as f:
        json.dump(x,f,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False)
        f.write('\n')


def tree(p):
    return {str(f.relative_to(p)):[f.stat().st_size,sha(f)] for f in sorted(p.rglob('*')) if f.is_file()}


def caller(e,a):
    import build
    import sites
    d=e/a
    old=e/'scan'/a
    b=read(old/'build.json')
    d.mkdir()
    cc='/usr/bin/cc' if a==ARCH[0] else '/workspace/arch/armcc'
    header=e/'scan/parents'/a/'include'
    flags=['-Wall','-Wextra','-Werror','-std=c11','-O2','-DNDEBUG']
    for name in ('cwebp','enter','libwebp.a','libwebp.so.7.2.0','sdk.tar.gz',
                 'parent-d1-frozen-selection.json','parent-seal.json','parent-d1-seal.json',
                 'F0-static','F0-symbols.json'):
        shutil.copy(old/name,d)
    for name in ['libwebp.so.7.2.0','cwebp']:
        for suffix in ['.elf','.nm']:
            shutil.copy(old/(name+suffix),d)
    for p in ['A','B']:
        (d/p).mkdir()
        for f in (old/p).glob('libsharpyuv*'):
            shutil.copy(f,d/p)
    lib=d/'link'
    lib.mkdir()
    for obj,target in [('libwebp.so','libwebp.so.7.2.0'),('libsharpyuv.so','A/libsharpyuv.so.0.1.2'),
                       ('libsharpyuv.so.0','A/libsharpyuv.so.0.1.2')]:
        shutil.copy(d/target,lib/obj)
    def run(args,log):
        command=[cc,*map(str,args)]
        env=dict(PATH=os.environ['PATH'],LC_ALL='C')
        p=subprocess.run(command,cwd=d,env=env,capture_output=True)
        put(log.with_suffix('.json'),dict(argv=command,cwd=str(d),env=env,status=p.returncode))
        for stream in ['stdout','stderr']:
            log.with_suffix('.'+stream).write_bytes(getattr(p,stream))
        if p.returncode:
            raise ValueError(p.stderr.decode()[-1400:])
    run([*flags,e/'noise/clock.c','-o','clock'],d/'clock-compile')
    for who in ('direct','webp'):
        run([*flags,'-I',header,'-I',header/'webp','-I',e/'include',*(['-DDIRECT'] if who=='direct' else []),
             '-c',e/'noise/client.c','-o',who+'.o'],d/(who+'-compile'))
        run([who+'.o','-Llink','-Wl,-rpath-link,link','-Wl,-rpath,'+b['cwd']+'/dynamic/lib',
             '-l'+('webp' if who=='webp' else 'sharpyuv'),'-o',who],d/(who+'-shared'))
        path=b['cwd']+'/external/'+who
        b['shared'][who]=build.bind(d/who,path,False,False)
        for p in ['A','B']:
            dest=d/p
            archive=dest/'libsharpyuv.a'
            # The command is identical on both sides, including the archive basename.
            scratch=d/'libsharpyuv.a'
            if scratch.exists():
                scratch.chmod(0o600)
            shutil.copyfile(archive,scratch)
            args=[who+'.o']+(['libwebp.a'] if who=='webp' else [])+['libsharpyuv.a','-lm',
                   '-Wl,-Map='+who+'.map,--cref,-t,-t','-o','s'+who]
            put(dest/(who+'-inputs.json'),{n:sha(d/n) for n in args if n.endswith(('.a','.o'))})
            run(args,dest/(who+'-link'))
            (d/('s'+who)).rename(dest/who)
            (d/(who+'.map')).rename(dest/(who+'.map'))
            b[p][who]=build.bind(dest/who,path,True,who=='webp')
    put(d/'build.json',b)
    put(d/'sites.json',{k:sites.locate(e,a,k) for k in ('sharp','webp')})


def jobs(e,a,g,pairs):
    b=read(e/a/'build.json')
    root=b['cwd']
    names=[root+'/inputs/'+n+'.rgba' for n in SAMPLES]
    label=a+'-'+g
    for j in read(e/'scan/checks'/(label+'.json')):
        if j['stage']=='F0':
            yield j
    def job(stage,phase,provider,mode):
        uid=stage+'-'+phase+'-'+mode
        who='webp' if mode in ['serial','duo','gate'] else 'direct'
        if mode in SAMPLES:
            who='cwebp'
        app=b[provider if g=='S1' else 'shared'][who]
        sample=mode if who=='cwebp' else ('scan3' if mode=='gate' else 'kodim01' if mode=='duo' else 'scan1')
        inp=sample+('.png' if who=='cwebp' else '.rgba')
        argv=[app['path']]
        if who=='cwebp':
            argv+=['-quiet','-q','75','-m','4','-sharp_yuv',root+'/inputs/'+inp,'-o']
        else:
            argv+=[mode,'measure' if phase=='AA' else 'check',*names]
        argv.append(root+'/out/'+uid)
        case=dict(consumer=who,provider=provider,sample=sample,input=inp,digest=sha(e/'inputs'/inp),grade=g,arch=a)
        case['files']=[inp] if who=='cwebp' else [n+'.rgba' for n in SAMPLES]
        j=dict(stage=stage,phase=phase,id=uid,case=case,mode=mode,exe=app['sha256'],argv=argv)
        if mode=='gate':
            j.update(sites=read(e/a/'sites.json')['webp' if g=='S1' else 'sharp']['sites'],omit='residue')
        return j
    modes=MODES+([] if g=='S1' else SAMPLES)
    for provider in ('A','B'):
        for phase in ('F1','F2'):
            for mode in modes:
                yield job(provider,phase,provider,mode)
    # Re-enable the complete scan observer AFTER F2. Exercise the live residue gate.
    yield job('post','F1','B','gate')
    yield job('post','F2','B','serial')
    for mode in modes:
        yield job('return','F2','A',mode)
    for pair in range(pairs):
        for side in (['left','right'] if pair%2==0 else ['right','left']):
            for mode in modes:
                yield job(f'p{pair:02d}'+side,'AA','A',mode)


def stage(s,e,pairs):
    need(sha(s/'manifest.json')==SCAN and sha(ROOT/'argb-scans/receipt.json')==RECEIPT,'scan seal')
    e.mkdir(parents=True)
    shutil.copytree(s,e/'scan')
    shutil.copy(ROOT/'argb-scans/receipt.json',e/'scan-receipt.json')
    shutil.copytree(HERE,e/'noise',ignore=shutil.ignore_patterns('__pycache__'))
    shutil.copytree(s/'inputs',e/'inputs')
    shutil.copytree(s/'parents/x86_64/include/webp',e/'include/src/webp')
    (e/'include/src/dsp').mkdir()
    shutil.copy(s/'parents/cpu.h',e/'include/src/dsp/cpu.h')
    sys.path[:0]=[str(s/'tools/matrix'),str(s/'scans')]
    for a in ARCH:
        caller(e,a)
        for g in GRADES:
            put(e/'expected'/(a+'-'+g+'.json'),list(jobs(e,a,g,pairs)))
    t=e/'harness/matrix'
    t.mkdir(parents=True)
    shutil.copytree(s/'tools/d1',e/'harness/d1')
    orig=(s/'tools/matrix/vm.py').read_text()
    orig=orig.replace("grade=='S1' and scope=='screen'","grade=='S1'")
    orig=orig.replace("    shutil.copy(e/arch/'enter'", "    shutil.copy(e/arch/'clock',base)\n    shutil.copy(e/arch/'enter'")
    orig=orig.replace("        shutil.copy(e/arch/'F0-static'", "        (target/'upstream/client').rename(base/'normal')\n        shutil.copy(e/arch/'F0-static'")
    orig=orig.replace("{r['case']['input'] for r in jobs}", "{n for r in jobs for n in r['case'].get('files',[r['case']['input']])}")
    shutil.copy(e/'noise/affinity.py',t)
    orig=orig.replace("    subprocess.run(args,check=True)", "    from affinity import monitor\n    vm['samples']=monitor(args)")
    (t/'vm.py').write_text(orig)
    shutil.copy(s/'tools/matrix/init',t)
    shutil.copy(e/'noise/guest.py',t)
    prelude=(s/'scans/batch.py').read_text().split('jobs = json.loads')[0]
    (t/'batch.py').write_text(prelude+(e/'noise/observe_aa.py').read_text())
    for name in ['bench.py','oracle.rs','kodak.csv']:
        shutil.copy(HERE.parent/name,e/'noise')
    for a in ARCH:
        shutil.copy(HERE.parents[1]/'docs/results'/a/'summary.csv',e/a/'history.csv')
    print('prepared',e,flush=True)


if __name__=='__main__':
    stage(Path(sys.argv[1]).resolve(),Path(sys.argv[2]).resolve(),int(sys.argv[3]))

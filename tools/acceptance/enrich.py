# SPDX-License-Identifier: BSD-3-Clause
"""Acquire extra origin and development checks. Never write to the official SDK or installation."""
import io
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tarfile
import time
from tempfile import TemporaryDirectory

HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE),str(HERE.parent/'fault')]
from spec import ARCH,SHARP,digest,need,read,write,sha

W=Path('/workspace')
GUEST=W/'arch/host/usr'
TOOLCHAIN=GUEST/'aarch64-linux-gnu'


def make_control(pkg,dest,upstream):
    with tarfile.open(pkg) as original,tarfile.open(dest,'x:gz') as copy:
        for m in original:
            raw=original.extractfile(m).read() if m.isfile() else None
            if m.name=='sdk/lib/'+upstream.name:
                raw=upstream.read_bytes()
            if m.name=='sdk/manifest.json':
                manifest=json.loads(raw)
                manifest['files']['lib/'+upstream.name]=digest(upstream)
                raw=json.dumps(manifest,sort_keys=True,indent=2).encode()+b'\n'
            if raw is not None:
                m.size=len(raw)
            copy.addfile(m,None if raw is None else io.BytesIO(raw))


def dev(a,inputs,d):
    arm=a=='aarch64'
    cc='/workspace/arch/armcc' if arm else '/usr/bin/cc'
    cmd=[str(GUEST/'bin/qemu-aarch64'),'-L',str(TOOLCHAIN)] if arm else []
    sdk=inputs/'candidate/sdk.tar.gz'
    log={}
    with TemporaryDirectory(dir=d) as tmp:
        t=Path(tmp)
        install=t/'sdk'
        lib=install/'lib'
        with tarfile.open(sdk) as ar:
            ar.extractall(t,filter='data')
        original=inputs/'dynamic'
        moved=t/'moved'
        shutil.copytree(original,moved,symlinks=True,copy_function=shutil.copyfile)
        shutil.copyfile(lib/SHARP,moved/'lib'/SHARP)
        env=dict(PATH=os.environ['PATH'],LC_ALL='C',PKG_CONFIG_LIBDIR=str(lib/'pkgconfig'))
        def execute(tag,args,allow=False):
            proc=subprocess.run(args,cwd=t,env=env,text=True,capture_output=True)
            log[tag]=dict(cmd=list(map(str,args)),status=proc.returncode,stdout=proc.stdout,stderr=proc.stderr)
            if not allow:
                need(not proc.returncode,tag+' '+proc.stderr[-500:])
            return proc.stdout.strip()
        flags=shlex.split(execute('pc',['pkg-config','--cflags','--libs','libsharpyuv']))
        static=shlex.split(execute('pc-static',['pkg-config','--static','--libs','libsharpyuv']))
        execute('version',['pkg-config','--modversion','libsharpyuv'])
        execute('compile',[cc,'-O2','-c',HERE/'sdk.c',*[s for s in flags if s.startswith('-I')],'-o','consumer.o'])
        execute('shared',[cc,'consumer.o',*flags,'-Wl,-rpath,'+str(lib),'-o','shared'])
        i=static.index('-lsharpyuv')
        execute('static',[cc,'consumer.o',*static[:i],'-Wl,-Bstatic','-lsharpyuv','-Wl,-Bdynamic',*static[i+1:],
                          '-Wl,-Map=static.map,--cref,-t,-t','-o','archive'])
        execute('configure',['cmake','-S',HERE,'-B',t/'build','-DCMAKE_C_COMPILER='+cc,
                '-DWebP_DIR='+str(moved/'share/WebP/cmake')]+(
                ['-DCMAKE_SYSTEM_NAME=Linux','-DCMAKE_SYSTEM_PROCESSOR=aarch64'] if arm else []))
        execute('build',['cmake','--build',t/'build','--verbose'])
        for name in ['shared','archive','build/imported']:
            exe=t/name
            tag=exe.name
            location=execute('run-'+tag,cmd+[exe]).splitlines()[0]
            log['run-'+tag]['provider']=digest(location)
            execute('elf-'+tag,['readelf','-WdhV',exe])
            shutil.copyfile(exe,d/tag)
        for name in ['static.map','consumer.o']:
            shutil.copyfile(t/name,d/name)
        targets=moved/'share/WebP/cmake'
        write(d/'cmake.json',{str(p.relative_to(moved)):digest(p) for p in targets.iterdir()})
        # Leave the linker name in place and withdraw only the SONAME link in a disposable copy.
        (lib/'libsharpyuv.so.0').rename(t/'unused-link')
        need((lib/'libsharpyuv.so').is_symlink(),'missing dev link')
        execute('withdrawn',cmd+[t/'shared'],True)
        gone=log['withdrawn']
        if gone['status']!=127:
            other=Path(gone['stderr'].strip())
            need(other.is_absolute() and other.is_file() and not other.is_relative_to(t),'unknown loader result')
            gone['provider']=digest(other)
            copy=d/'fallback.so'
            shutil.copyfile(other,copy)
        os.symlink(SHARP,lib/'libsharpyuv.so.0')
        shutil.copyfile(inputs/'upstream'/SHARP,lib/SHARP)
        links={n:os.readlink(lib/n) for n in ['libsharpyuv.so','libsharpyuv.so.0']}
        name=execute('wrong',cmd+[t/'shared']).splitlines()[0]
        log['wrong']['provider']=digest(name)
        write(d/'dev.json',dict(links=links,log=log,cwd=tmp,env=env,sdk=digest(sdk),archive=digest(lib/'libsharpyuv.a')))


def get(e,roots=None):
    base=e/'additional'
    lock=read(e/'rules.json')
    for k,h in lock['acquire'].items():
        need(h==digest(k),'unapproved acquisition tool '+k)
    for k,item in lock['files'].items():
        need(digest(e/k)==item[1],'unapproved rule input '+k)
    for k in ['enrich.py','sdk.c','CMakeLists.txt']:
        need(digest(HERE/k)==digest(e/'tools/acceptance'/k),'acquisition source')
    base.mkdir()
    start=time.time_ns()
    versions={k:subprocess.check_output([k,'--version'],stderr=subprocess.STDOUT,text=True).splitlines()[0]
              for k in lock['acquire']}
    shutil.copyfile(W/'deps/libwebp-1.6.0.tar.gz',base/'upstream.tar.gz')
    for a in ARCH:
        inputs=roots/a if roots else W/('m2/verified/x86/d1' if a=='x86_64' else 'arch/verified/arm-static/d1')
        d=base/a
        d.mkdir()
        def git(*args):
            return subprocess.check_output(['git',*args],cwd=HERE.parents[1])
        b=read(inputs/'candidate/build.json')
        (d/'commit').write_bytes(git('cat-file','commit',b['commit']))
        (d/'source.tar').write_bytes(git('archive',b['commit']))
        for name in [SHARP,'libsharpyuv.a']:
            make_control(inputs/'candidate/sdk.tar.gz',d/(name+'.tar.gz'),inputs/'upstream'/name)
        dev(a,inputs,d)
    write(base/'tools.json',dict(start=start,end=time.time_ns(),rules=digest(e/'rules.json'),
          actual={p:digest(p) for p in lock['acquire']},versions=versions))


if __name__=='__main__':
    get(Path(sys.argv[1]).resolve())

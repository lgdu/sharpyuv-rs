# SPDX-License-Identifier: BSD-3-Clause
"""Reuse the exact M2 series clients. Rebind P1 and relink the static consumers."""
from pathlib import Path
import shutil
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent/'acceptance')]
import measure as mem
import series_jobs
import collect
from spec import ROOTS, read, digest, write, need, SHARP
import build

OLD = mem.WORK/'acceptance/run'
FAULT = mem.WORK/'fault-final/e'


def copy(src, dst):
    dst.parent.mkdir(exist_ok=True, parents=True)
    shutil.copyfile(src,dst)


def prepare(e):
    v = e/'smoke'
    v.mkdir()
    lock = read(OLD/'manifest.json')
    need(digest(OLD/'manifest.json') == read(OLD/'seal.json')['manifest'], 'parent lock')
    tools = read(OLD/'freeze.json')
    for k in ('decoder.so','trio.rgba','inputs.json'):
        copy(OLD/k,v/k)
    build.WEB_API = ['WebPEncode','WebPPictureImportRGBA']
    for arch, root in mem.PARENTS.items():
        d = v/arch
        old = OLD/arch
        p1 = e/arch/'P1/candidate/sdk/lib'
        for f in old.iterdir():
            if f.is_file() and f.suffix != '.json' and f.name != 'used-B.a':
                copy(f,d/f.name)
        for f in (old/'A').iterdir():
            if f.name not in ('webp','webp.elf','webp.nm','webp.map','client','direct','link.map') and not f.name.startswith('webp-'):
                copy(f,d/'A'/f.name)
        for f in d.rglob('*'):
            if f.is_file():
                need(digest(f)==lock[str(f.relative_to(v))][1],'M2 copy')
        b = read(old/'build.json')
        cc = read(old/'A/webp-link.json')['argv'][0]
        need(digest(cc)==b['compiler'],'compiler')
        copy(root.parent/'link/client.o',d/'client.o')
        copy(FAULT/arch/'direct.o',d/'direct.o')
        copy(p1/SHARP,d/'B'/SHARP)
        copy(p1/'libsharpyuv.a',d/'B/libsharpyuv.a')
        b['B']['sharp']=build.bind(d/'B'/SHARP,b['A']['sharp']['path'],True,False)
        b['B']['archive']=digest(d/'B/libsharpyuv.a')
        for provider in ('A','B'):
            dest = d/provider
            copy(dest/'libsharpyuv.a',d/'libsharpyuv.a')
            for name in ('client','direct','webp'):
                is_web = name == 'webp'
                cmd = [cc,name+'.o'] + (['libwebp.a'] if is_web else []) + ['libsharpyuv.a','-lm']
                if name == 'client':
                    cmd.append('-pthread')
                cmd += ['-Wl,-Map='+name+'.map,--cref,-t,-t','-o','s'+name]
                env = {'LC_ALL':'C','PATH':'/usr/bin:/bin'}
                r = subprocess.run(cmd,env=env,cwd=d,capture_output=True,check=True)
                write(dest/(name+'-link.json'),dict(cwd=str(d),argv=cmd,env=env))
                write(dest/(name+'-inputs.json'),{k:digest(d/k) for k in cmd if k.endswith(('.o','.a'))})
                for stream in ('stdout','stderr'):
                    (dest/(name+'-link.'+stream)).write_bytes(getattr(r,stream))
                (d/('s'+name)).rename(dest/name)
                (d/(name+'.map')).rename(dest/('link.map' if name=='client' else name+'.map'))
                obj = build.bind(dest/name,b[provider][name]['path'],True,is_web)
                # M1's ARM calibrator was linked inside an ARM guest. Reuse
                # its original object and calibrate both new cross-links.
                if provider=='A' and (arch,name)!=('aarch64','client'):
                    need(digest(dest/name)==lock[arch+'/A/'+name][1],'different original '+name)
                b[provider][name]=obj
        (d/'libsharpyuv.a').rename(d/'last-input.a')
        write(d/'build.json',b)
        for g in ROOTS:
            write(d/(g+'.json'),series_jobs.schedule(b,g))
        copy(OLD/'parents'/arch/'d1.json',v/'parents'/arch/'d1.json')
        runtime=read(OLD/'parents'/arch/'runtime.json')
        key=b['B']['sharp']['path']
        runtime['B'][key].update(sha256=digest(p1/SHARP),size=(p1/SHARP).stat().st_size)
        write(v/'parents'/arch/'runtime.json',runtime)
    shutil.copytree(OLD/'tools',v/'tools',copy_function=shutil.copyfile)
    for f in (v/'tools').rglob('*'):
        if f.is_file():
            need(digest(f)==lock[str(f.relative_to(v))][1],'M2 tool')
    copy(HERE/'series_jobs.py',v/'tools/acceptance/jobs.py')
    copy(HERE/'smoke.py',v/'tools/acceptance/smoke.py')
    write(v/'freeze.json',dict(tools,files=mem.files(v),time_ns=time.time_ns(),version='M3-argb-smoke-1'))


if __name__ == '__main__':
    e = Path(sys.argv[1]).resolve()
    if len(sys.argv)==2:
        prepare(e)
    else:
        v = e/'smoke'
        collect.collect(v,v/'raw',*sys.argv[2:])

# SPDX-License-Identifier: BSD-3-Clause
"""Compile each grid object once and bind it to both sealed providers."""
from pathlib import Path
import os
import shutil
import subprocess
import sys
import time

from spec import ARCHIVE, CLIENTS, LIB, MACHINES, ROOTS, digest, read, write, need, schedule, roster
HERE = Path(__file__).resolve().parent
TOOLS = HERE.parent
W = Path('/workspace')
sys.path.insert(0, str(TOOLS/'d1'))
import capture


def execute(folder, args, dest):
    env = dict(PATH='/usr/bin:/bin', LC_ALL='C')
    start = time.monotonic_ns()
    p = subprocess.run(args, cwd=folder, env=env, capture_output=True)
    dest.with_suffix('.stdout').write_bytes(p.stdout)
    dest.with_suffix('.stderr').write_bytes(p.stderr)
    write(dest.with_suffix('.json'), dict(cwd=str(folder), argv=args, env=env, status=p.returncode,
                                          start=start, end=time.monotonic_ns()))
    need(p.returncode == 0, p.stderr.decode()[-1200:])


def bind(path, logical, provider):
    raw = subprocess.check_output(['nm','-nC','--defined-only',path],text=True)
    path.with_suffix(path.suffix+'.nm').write_text(raw)
    path.with_suffix(path.suffix+'.elf').write_bytes(subprocess.check_output(['readelf','-WlhdV',path]))
    symbols = capture.parse_symbols(path,raw,False) if provider else []
    for sym in symbols:
        sym['path'] = logical
    return dict(path=logical,sha256=digest(path),symbols=symbols)


def build(e, arch):
    arm = arch=='aarch64'
    src = W/('arch/verified/arm-static' if arm else 'm2/verified/x86')
    d1 = src/'d1'
    d = e/arch
    d.mkdir()
    parent = d/'parents'
    parent.mkdir()
    for name in ('manifest.json','seal.json','d1/manifest.json','d1/seal.json','d1/frozen/selection.json',
                 'd1/candidate/build.json','d1/upstream/build.log','d1/upstream/source.json',
                 'd1/upstream/dynamic/CMakeCache.txt','d1/upstream/static/CMakeCache.txt'):
        shutil.copyfile(src/name,parent/name.replace('/','-'))
    m = read(src/'manifest.json')
    m1 = read(d1/'manifest.json')
    need(digest(src/'manifest.json')==read(src/'seal.json')['sha256'] and
         digest(d1/'manifest.json')==m['d1']['manifest.json'][1]==read(d1/'seal.json')['sha256']
         and digest(d1/'seal.json')==m['d1']['seal.json'][1], 'M1 seals')
    def copy(relative,path):
        group,name = relative.split('/',1)
        original = d1/relative
        need(m1[group][name]==m['d1'][relative]==[original.stat().st_size,digest(original)],relative)
        shutil.copyfile(original,path)
    base = W/'m2'/MACHINES[arch][1]
    shutil.copyfile(base/'initrd/expected.json',parent/'runtime.json')
    shutil.copyfile(base/'initrd/plan.json',parent/'deployment.json')
    cwd = read(parent/'deployment.json')['cwd']
    copy('candidate/sdk.tar.gz',d/'sdk.tar.gz')
    copy('upstream/4x2.rgba',d/'4x2.rgba')
    copy('upstream/client',d/'client')
    (d/'include/sharpyuv').mkdir(parents=True)
    for name in ['sharpyuv.h','sharpyuv_csp.h']:
        copy('dynamic/include/webp/sharpyuv/'+name,d/'include/sharpyuv'/name)
    cc = '/workspace/arch/armcc' if arm else '/usr/bin/cc'
    libdir = cwd+'/dynamic/lib'
    b = dict(arch=arch,cwd=cwd,cc=cc,compiler=digest(cc),version=subprocess.check_output([cc,'--version'],text=True),
             parent=digest(src/'seal.json'),d1=digest(d1/'seal.json'),sdk=digest(d/'sdk.tar.gz'),
             shared={'client':bind(d/'client',cwd+'/upstream/client',False)},objects={})
    for p in ('A','B'):
        dest = d/p
        dest.mkdir()
        folder = 'candidate/sdk/lib/' if p=='B' else 'upstream/'
        for name in (ARCHIVE,LIB):
            copy(folder+name,dest/name)
        for name in ('client','link.map','binding.json'):
            old = src/'links'/p/'client'/name
            need(digest(old)==m['links'][f'{p}/client/{name}'][1],'M1 F0')
            shutil.copyfile(old,dest/name)
        b[p] = dict(archive=digest(dest/ARCHIVE),sharp=bind(dest/LIB,libdir+'/'+LIB,True),
                    client=bind(dest/'client',cwd+'/upstream/client',True))
    need(b['A']['archive']==m1['static']['lib/'+ARCHIVE][1] and
         b['A']['sharp']['sha256']==m1['dynamic']['lib/'+LIB][1],'upstream installation')
    (d/'A/libsharpyuv.so').symlink_to(LIB)
    for i,who in enumerate(CLIENTS):
        opts = ['-std=c11','-O2','-Wall','-Wextra','-Werror','-DNDEBUG' if i else '-UNDEBUG','-Iinclude']
        execute(d,[cc,*opts,'-c','../tools/c_client.c','-o',who+'.o'],d/(who+'-compile'))
        b['objects'][who]=digest(d/(who+'.o'))
        execute(d,[cc,who+'.o','-LA','-Wl,-rpath,'+libdir,'-lsharpyuv','-o',who],d/(who+'-dynamic'))
        b['shared'][who]=bind(d/who,cwd+'/external/'+who,False)
    (d/'A/libsharpyuv.so').unlink()
    for p in ('A','B'):
        shutil.copyfile(d/p/ARCHIVE,d/ARCHIVE)
        for who in CLIENTS:
            spec = {k:digest(d/k) for k in (who+'.o',ARCHIVE)}
            need(spec[who+'.o']==b['objects'][who] and spec[ARCHIVE]==b[p]['archive'],'link inputs')
            write(d/p/(who+'-inputs.json'),spec)
            cmd=[cc,who+'.o',ARCHIVE,'-lm','-Wl,-Map='+who+'.map,--cref,-t,-t','-o','application']
            execute(d,cmd,d/p/(who+'-link'))
            (d/'application').rename(d/p/who)
            (d/(who+'.map')).rename(d/p/(who+'.map'))
            b[p][who]=bind(d/p/who,cwd+'/external/'+who,True)
    (d/ARCHIVE).unlink()
    write(d/'build.json',b)
    for grade in ROOTS:
        write(d/(grade+'.json'),schedule(grade,b))


def prepare(e):
    e.mkdir()
    (e/'tools').mkdir()
    for name in ('c_client.c','c_grid.py'):
        shutil.copyfile(TOOLS/name,e/'tools'/name)
    write(e/'cases.json',roster())
    for arch in MACHINES:
        build(e,arch)


if __name__=='__main__':
    prepare(Path(sys.argv[1]).resolve())

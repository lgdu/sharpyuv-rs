#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""M3 unprobed regression, using the M2 grid executables and relocatable objects."""
from pathlib import Path
import shutil
import subprocess
import sys
import time
from measure import PARENTS, QEMU, WORK, blob, digest, files, need, read, save

LOCK = 'be68ad37246937d1cbafcf77679aa377911c145ee53e82b551e6a503157eaf8d'
MODES = ('assertions', 'ndebug')


def prepare(e):
    src = WORK/'grid/e'
    root = e/'grid'
    root.mkdir()
    need(digest(src/'manifest.json') == LOCK, 'M2 grid')
    shutil.copyfile(src/'manifest.json', root/'parent.json')
    lock = read(root/'parent.json')

    def copy(key):
        need(digest(src/key) == lock[str(key)][1], 'client input')
        (root/key).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src/key, root/key)

    copy(Path('tools/c_grid.py'))
    for arch in PARENTS:
        d = root/arch
        for mode in MODES:
            copy(Path(arch)/mode)
            (d/mode).chmod(0o755)
            for suffix in ('.o','-compile.json','-dynamic.json'):
                copy(Path(arch)/(mode+suffix))
            key = Path(arch)/'A'/(mode+'-link.json')
            copy(key)
            link = read(root/key)
            for provider in ('A','B'):
                out = d/provider
                out.mkdir(exist_ok=True)
                archive = e/'smoke'/arch/provider/'libsharpyuv.a'
                shutil.copyfile(archive, d/'libsharpyuv.a')
                p = subprocess.run(link['argv'], env=link['env'], cwd=d, check=True, capture_output=True)
                save(out/(mode+'-relink.json'), dict(argv=link['argv'], env=link['env'], cwd=str(d),
                      compiler=digest(link['argv'][0]), obj=digest(d/(mode+'.o')), archive=digest(archive),
                      stdout=p.stdout.decode(), stderr=p.stderr.decode(), status=p.returncode))
                (d/'application').rename(out/mode)
                (d/(mode+'.map')).rename(out/(mode+'.map'))
                if provider == 'A':
                    need(digest(out/mode) == lock[arch+'/A/'+mode][1], 'A relink')
        (d/'libsharpyuv.a').unlink()
    save(root/'freeze.json',dict(files=files(root),time=time.time_ns()))


def run(e, arch, provider, kind, mode, action):
    d = e/'grid'/arch
    lib = e/arch/('P1' if provider == 'B' else 'A')
    exe = d/provider/mode if kind=='static' else d/mode
    out = d/'results'/provider/kind/mode
    out.mkdir(exist_ok=True, parents=True)
    env = {'LC_ALL':'C'}
    arg = [str(exe), str(out/(action+'.csv'))] + ([] if action=='full' else ['--'+action])
    extra = {'LD_LIBRARY_PATH':str(lib), 'LD_DEBUG':'bindings'} if kind=='dynamic' else {}
    if arch == 'aarch64':
        arg = [str(QEMU),'-cpu','cortex-a72','-L',str(WORK/'arch/guest'),'-U','LD_LIBRARY_PATH',
               *[v for k,val in extra.items() for v in ('-E',k+'='+val)], *arg]
        env['LD_LIBRARY_PATH'] = str(WORK/'arch/host/usr/lib/x86_64-linux-gnu')
    else:
        env.update(extra)
    start = time.time_ns()
    p = subprocess.run(arg, env=env, capture_output=True)
    (out/(action+'.stderr')).write_bytes(p.stderr)
    save(out/(action+'.json'), dict(start=start,end=time.time_ns(),exe=digest(exe),argv=arg,env=env,
                                    status=p.returncode,output=blob(e,p.stdout)))
    need(p.returncode == int(action=='reject'), str(p.stderr[-400:]))


if __name__ == '__main__':
    e = Path(sys.argv[1]).resolve()
    prepare(e)
    for arch in PARENTS:
        for provider in ('A','B'):
            for kind in ('dynamic','static'):
                for mode in MODES:
                    for action in ('full','skip','reject'):
                        run(e,arch,provider,kind,mode,action)
                    print(arch,provider,kind,mode,flush=True)

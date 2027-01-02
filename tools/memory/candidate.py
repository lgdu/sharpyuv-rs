#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Create two new candidates exactly once. Keep upstream and P0 immutable."""
from pathlib import Path
import shutil
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent/'d1')]
import package
from measure import WORK, SHARP, PARENTS, read, save, digest, files, need


def make(e):
    base = read(e/'baseline.json')
    for name, item in base['files'].items():
        need(digest(e/name) == item[1], 'changed baseline '+name)
    for name in ('measure.py','probe.c'):
        need(digest(HERE/name) == digest(e/'tools'/name), 'different client')
    rev = package.run('git','rev-parse','HEAD')
    need(not package.run('git','status','--porcelain'), 'clean checkout required')
    shutil.copyfile(HERE/'candidate.py', e/'tools/candidate.py')
    shutil.copyfile(HERE.parent/'d1/package.py', e/'tools/package.py')
    (e/'source.tar').write_bytes(subprocess.check_output(['git','archive',rev], cwd=package.ROOT))
    (e/'commit').write_bytes(subprocess.check_output(['git','cat-file','commit',rev], cwd=package.ROOT))
    builds = {}
    for arch, root in PARENTS.items():
        p = e/arch/'P1'
        p.mkdir()
        dst = p/'candidate'
        b = package.build(dst, False, WORK/'arch/armcc' if arch == 'aarch64' else None)
        need(b['commit'] == rev and b['target'] == arch+'-unknown-linux-gnu', 'candidate revision')
        package.package(dst, b, root/'upstream'/SHARP, root/'upstream/libsharpyuv.a')
        package.verify(dst)
        for provider in ('A','P0','P1'):
            path = e/arch/provider/'libsharpyuv.so.0'
            if provider == 'P1':
                shutil.copyfile(dst/'sdk/lib'/SHARP,path)
                need(digest(path) == b['artifacts']['libsharpyuv_c.so']['sha256'],'install')
            symbols = subprocess.check_output(['nm','-nSC','--defined-only',path])
            (path.parent/'symbols.txt').write_bytes(symbols)
            (path.parent/'elf.txt').write_bytes(subprocess.check_output(['readelf','-WlhdV',path]))
        builds[arch] = dict(id=b['build_id'], sdk=digest(dst/'sdk.tar.gz'), build=digest(dst/'build.json'))
        print(arch, builds[arch], flush=True)
    approved = files(e)
    save(e/'candidate.json',dict(commit=rev, builds=builds, approved=approved, time=time.time_ns()))


if __name__ == '__main__':
    make(Path(sys.argv[1]).resolve())

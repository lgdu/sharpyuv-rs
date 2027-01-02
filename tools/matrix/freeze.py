# SPDX-License-Identifier: BSD-3-Clause
"""Run before starting any formal case. No candidate result is read here."""
import ctypes
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import time
import zlib
import audit
import schedule
import screen
from planes import need
from roster import HOSTS,sha
from build import put

TOOLS=Path(__file__).resolve().parents[1]
W=Path('/workspace')

def inventory(root):
    return {str(f.relative_to(root)):[f.stat().st_size,sha(f.read_bytes())]
            for f in sorted(root.rglob('*')) if f.is_file()}

def freeze(e,check):
    p1=(e/'p1-manifest.json').is_file()
    if p1:
        __version__='sealed pixels, no resampling'
        import identity
    else:
        from PIL import __version__
    lock=audit.load(e)
    exp=e/'expected'
    exp.mkdir()
    registry=[]
    report={}
    for arch in HOSTS:
        parent=W/('m2/verified/x86' if arch=='x86_64' else 'arch/verified/arm-static')
        d=e/arch
        b=screen.read(d/'build.json')
        if p1:
            identity.build(e,arch)
            identity.parents(e,arch,b)
            selection=screen.read(d/'parent-d1-frozen-selection.json')
        else:
            for f in ['seal.json','d1/seal.json','d1/frozen/selection.json','d1/candidate/build.json',
                      'd1/candidate/package.json','d1/upstream/source.json','d1/upstream/build.log']:
                shutil.copyfile(parent/f,d/('parent-'+f.replace('/','-')))
            selection=screen.read(parent/'d1/frozen/selection.json')
        need(selection['archive']==sha((d/'sdk.tar.gz').read_bytes())
             and selection['original']==b['A']['sharp']['sha256']
             and selection['candidate']==b['B']['sharp']['sha256'],'M1 selection')
        for grade in ['D1','D2','S1']:
            label=arch+'-'+grade
            run=check/label
            dest=e/'screen'/label
            dest.mkdir(parents=True)
            shutil.copytree(run/'results',dest/'results')
            for name in ['vm.json','jobs.json']:
                shutil.copy(run/name,dest)
            shutil.copy(check/(label+'.log'),dest/'console.log')
            report[label]=screen.validate(e,dest,arch,grade)
            jobs=schedule.cases(e,arch,grade,'formal')
            put(exp/(label+'.json'),jobs)
            registry.extend(j['case'] for j in jobs if j['stage']!='rollback')
    need(len({audit.key(r) for r in registry})==len(registry),'request collision')
    put(e/'preflight.json',dict(coverage=audit.check(lock,registry),selection=report,formal=len(registry)))
    for sub in ['matrix','d1','static']:
        shutil.copytree(TOOLS/sub,e/'tools'/sub,ignore=shutil.ignore_patterns('__pycache__'))
    shutil.copytree(TOOLS.parent/'src',e/'diagnostic/src')
    tools=[Path(sys.executable),Path('/usr/bin/cc'),Path('/workspace/arch/armcc'),Path('/usr/bin/nm'),
           Path('/usr/bin/readelf'),Path('/lib/x86_64-linux-gnu/libc.so.6'),Path('/lib64/ld-linux-x86-64.so.2')]
    for name in ['aarch64-linux-gnu-gcc-14','qemu-aarch64','rustc','qemu-system-x86_64',
                 'qemu-system-aarch64','cpio']:
        tools.append(Path(shutil.which(name)))
    for folder in ['arm3','has3']:
        tools.extend(W/'m2'/folder/'initrd/usr/bin'/f for f in ['gdb','python3'])
    manifest=dict(time=time.time_ns(),python=sys.version,pillow=__version__,zlib=zlib.ZLIB_RUNTIME_VERSION,
                  os=platform.platform(),decoder=ctypes.CDLL(str(e/'decoder.so')).WebPGetDecoderVersion(),
                  binaries={str(p):sha(p.read_bytes()) for p in tools},v='0.7-M2-4.3.2/3',
                  limits=['no formal sweep claim','no F3','not a full M2 release'],
                  na={'S1':'static cwebp optional','log100':'12-bit direct options only'},
                  roster=sha((e/'roster.json').read_bytes()),files=inventory(e))
    if p1:
        manifest.update(v='v0.7-M3-P1-matrix',limits=['diagnostic passes only','F3 excluded'])
    put(e/'freeze.json',manifest)
    for f in e.rglob('*'):
        if f.is_file():
            f.chmod(f.stat().st_mode & ~0o222)
    print(sha((e/'freeze.json').read_bytes()),len(registry))

if __name__=='__main__':
    freeze(Path(sys.argv[1]).resolve(),Path(sys.argv[2]))

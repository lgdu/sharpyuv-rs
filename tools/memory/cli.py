#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Unmodified cwebp bitstream regression only. LD_DEBUG cannot count calls."""
from pathlib import Path
import shutil
import subprocess
import sys
import time
from measure import QEMU, WORK, PARENTS, digest, files, need, read, save

CASES = ('sharp','off','noasm','small','version')


def collect(e):
    base = e/'cli'
    for arch,root in PARENTS.items():
        d = base/arch
        d.mkdir(parents=True)
        for key in ('dynamic/bin/cwebp','dynamic/lib/libwebpdemux.so.2','upstream/4x2.png','upstream/5x5.png'):
            shutil.copyfile(root/key,d/Path(key).name)
        (d/'cwebp').chmod(0o755)
        need(digest(d/'cwebp')==read(e/'report.json')['origins'][arch]['cwebp'],'original cwebp')
    qemus = {str(q):digest(q) for q in (QEMU,QEMU.with_name('qemu-x86_64'))}
    save(base/'freeze.json',dict(files=files(base),qemu=qemus,cases=CASES,time=time.time_ns(),tool=digest(__file__)))
    for cpu,arch in [('native','x86_64'),('Nehalem','x86_64'),('cortex-a72','aarch64')]:
        d = base/arch
        for stage in ('A','P1','restore'):
            src = e/arch/('P1' if stage=='P1' else 'A')
            dest = d/cpu/stage
            dest.mkdir(parents=True)
            for key in CASES:
                opts = ['-quiet','-q','75','-m','4']
                if key!='off':
                    opts.append('-sharp_yuv')
                if key=='noasm':
                    opts.append('-noasm')
                image = d/('4x2.png' if key=='small' else '5x5.png')
                argv = [str(d/'cwebp')]+(['-version'] if key=='version' else [*opts,str(image),'-o','-'])
                env = dict(LC_ALL='C')
                libs = ':'.join(map(str,[src,e/arch,d]))
                if cpu=='native':
                    env.update(LD_LIBRARY_PATH=libs,LD_DEBUG='libs')
                else:
                    qemu = QEMU.with_name('qemu-'+arch)
                    prefix = ['-L',str(WORK/'arch/guest')] if arch=='aarch64' else []
                    argv = [str(qemu),'-cpu',cpu,*prefix,'-E','LD_LIBRARY_PATH='+libs,'-E','LD_DEBUG=libs',*argv]
                    env['LD_LIBRARY_PATH'] = str(WORK/'arch/host/usr/lib/x86_64-linux-gnu')
                start = time.time_ns()
                r = subprocess.run(argv,env=env,capture_output=True)
                (dest/(key+'.raw')).write_bytes(r.stdout)
                (dest/(key+'.log')).write_bytes(r.stderr)
                save(dest/(key+'.json'),dict(argv=argv,env=env,start=start,end=time.time_ns(),status=r.returncode,
                     output=digest(dest/(key+'.raw')),provider=digest(src/'libsharpyuv.so.0')))
                need(r.returncode==0 and r.stdout, str(r.stderr[-500:]))
            print(arch,cpu,stage,flush=True)


if __name__=='__main__':
    collect(Path(sys.argv[1]).resolve())

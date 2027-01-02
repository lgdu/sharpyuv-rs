#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Run the same large-frame cases on the emulated ARM CPU. Exclude host VmHWM."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import sys
import time
from measure import QEMU, WORK, blob, digest, files, need, read, save


def run(e, name, mode):
    d = e/'height'/name
    a = e/'aarch64'
    source = a/name
    library = source/'libsharpyuv.so.0'
    lock = read(e/'candidate.json')['approved']
    for f in (library,a/mode,a/'libwebp.so.7'):
        need(lock[str(f.relative_to(e))][1]==digest(f),'ARM client input')
    for index, case in enumerate(read(e/'height/freeze.json')['cases'],8):
        cmd = [str(QEMU),'-cpu','cortex-a72','-L',str(WORK/'arch/guest'),
               '-E','LD_LIBRARY_PATH='+str(source)+':'+str(a),str(a/mode),*map(str,case)]
        env = dict(LC_ALL='C',LD_LIBRARY_PATH=str(WORK/'arch/host/usr/lib/x86_64-linux-gnu'))
        start = time.time_ns()
        result = subprocess.run(cmd,env=env,capture_output=True)
        end = time.time_ns()
        key = f'{index:02}-{mode}'
        (d/(key+'.log')).write_bytes(result.stderr)
        need(result.returncode==0, str(result.stderr[-400:]))
        length = (4*case[0]+case[2])*case[1]
        raw = memoryview(result.stdout)
        # Reuse an existing blob only after checking the original ARM bytes.
        rec = dict(argv=cmd,env=env,exe=digest(a/mode),provider=digest(library),status=result.returncode,
                   start=start,end=end,input=blob(e,raw[:length]),output=[blob(e,raw[length:])])
        save(d/(key+'.json'),rec)
        print(name,key,end-start,flush=True)


if __name__=='__main__':
    e = Path(sys.argv[1]).resolve()
    root = e/'height'
    root.mkdir()
    meta = read(e/'aarch64/clients.json')
    need(meta['qemu']==digest(QEMU),'guest launcher')
    save(root/'freeze.json',dict(time=time.time_ns(),candidate=digest(e/'candidate.json'),qemu=meta['qemu'],
          collector=digest(__file__),cases=read(e/'x86_64/clients.json')['cases'][8:]))
    with ThreadPoolExecutor(2) as workers:
        for name in ('A','P0','P1'):
            if name=='P1':
                save(root/'reference.json',dict(files=files(root),time=time.time_ns()))
            (root/name).mkdir()
            futures = [workers.submit(run,e,name,mode) for mode in ('direct','encode')]
            for f in futures:
                f.result()

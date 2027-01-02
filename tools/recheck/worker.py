#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Fresh isolated verifier. No compiler, subprocess, network, source tree or previous reports."""
from pathlib import Path
import json
import os
import sys

here=Path(__file__).resolve().parent
sys.path.insert(0,str(here))
from setup import ARCH,need,digest,read


def run(mode,e):
    out=Path.cwd().resolve()
    need(sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode and __debug__
         and not any(out.iterdir()) and not out.is_relative_to(e),'use -IBS in an empty directory')
    stdlib=Path(os.__file__).resolve().parent
    paths=[e,stdlib,here.parent]
    if mode=='join':
        paths.extend(out.parent/k for k in ('matrix','grid','fault','series','ivy','origin','deployment','static'))
    dest=out/'report.json'
    def audit(event,args):
        if event.startswith(('socket.','subprocess.','os.exec','os.spawn','os.fork','os.posix_spawn',
                             'os.system','os.remove','os.rename','os.link','os.symlink','os.mkdir','os.chmod')):
            raise RuntimeError(event)
        if event=='ctypes.dlopen' and args[0]:
            need(mode in ('series','ivy') and Path(args[0]).resolve()==e/mode/'decoder.so','decoder')
        if event not in ('open','os.scandir','os.listdir') or isinstance(args[0],int):
            return
        f=Path(args[0] or '.').resolve()
        if f==dest:
            return
        if event=='open' and args[2] & (os.O_WRONLY|os.O_RDWR|os.O_TRUNC|os.O_CREAT):
            raise RuntimeError('write '+str(f))
        if f!=exe and not any(f.is_relative_to(p) for p in paths):
            raise RuntimeError('read '+str(f))
    exe=Path(sys.executable).resolve()
    sys.addaudithook(audit)
    if mode=='static':
        import staticcheck
        result={a:staticcheck.review(e,a) for a in ARCH}
    elif mode in ('deployment','series','ivy'):
        import runtime
        result=runtime.deployment(e) if mode=='deployment' else runtime.sequences(e,mode)
    elif mode in ('origin','join'):
        import verdict
        result=verdict.origins(e) if mode=='origin' else verdict.review(e,out.parent)
    else:
        raise ValueError(mode)
    with dest.open('x') as stream:
        json.dump(result,stream,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False)
        stream.write('\n')
    print(mode,digest(dest),flush=True)


if __name__=='__main__':
    run(sys.argv[1],Path(sys.argv[2]).resolve())

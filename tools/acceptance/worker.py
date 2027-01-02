# SPDX-License-Identifier: BSD-3-Clause
"""A separate isolated interpreter for each legacy verifier. No build or collector is reachable."""
import json
import os
from pathlib import Path
import runpy
import sys

HERE=Path(__file__).resolve().parent


def main():
    mode=sys.argv[1]
    paths=[Path(p).resolve() for p in sys.argv[2:]]
    root=paths[0]
    out=Path.cwd()
    if not (sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode and __debug__) or any(out.iterdir()):
        raise ValueError('expected -IBS and empty directory')
    stdlib=Path(os.__file__).resolve().parent
    exe=Path(sys.executable).resolve()
    allowed=paths+[stdlib,HERE.parent]
    dest=out/'report.json'
    def audit(event,args):
        if event.startswith(('socket.','subprocess.','os.exec','os.spawn','os.fork','os.posix_spawn',
                             'os.system','os.remove','os.rename','os.link','os.symlink','os.mkdir')):
            raise RuntimeError(event)
        if event=='ctypes.dlopen' and args[0] and Path(args[0]).resolve()!=root/'decoder.so':
            raise ValueError('decoder identity')
        if event not in ('open','os.scandir','os.listdir','os.chmod') or isinstance(args[0],int):
            return
        f=Path(args[0] or '.').resolve()
        if f==dest:
            return
        if event=='os.chmod' or (event=='open' and args[2] & (os.O_WRONLY|os.O_RDWR|os.O_TRUNC|os.O_CREAT)):
            raise RuntimeError('write '+str(f))
        if f!=exe and not any(f.is_relative_to(p) for p in allowed):
            raise RuntimeError('read '+str(f))
    sys.addaudithook(audit)
    if mode in ('cpu','d1'):
        script=root/('raw/replay_cpu.py' if mode=='cpu' else 'frozen/replay.py')
        sys.argv=[str(script),*map(str,paths[::-1]),'--output',str(dest)]
        sys.path.insert(0,str(script.parent))
        runpy.run_path(str(script),run_name='__main__')
        return
    sys.path.insert(0,str(HERE))
    if mode=='origin':
        import sequence
        import origin
        result={a:origin.review(root,ref/'d1',a) for a,ref in zip(sequence.ARCH,paths[1:],strict=True)}
    elif mode=='combine':
        import sequence
        import combine
        result=combine.review(root,paths[1])
    else:
        raise ValueError(mode)
    with dest.open('x') as stream:
        json.dump(result,stream,ensure_ascii=False,separators=(',',':'),sort_keys=True)
        stream.write('\n')


if __name__=='__main__':
    main()

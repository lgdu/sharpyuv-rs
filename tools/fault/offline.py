#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Run in a fresh working directory with an empty environment and no site packages."""
import hashlib
import json
import os
from pathlib import Path
import sys

def digest(f):
    with f.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()

def main():
    if not sys.flags.isolated or not sys.flags.no_site or not sys.dont_write_bytecode or not __debug__:
        raise SystemExit('use /usr/bin/python3 -IBS offline.py EVIDENCE')
    root=Path(sys.argv[1]).resolve(strict=True)
    output=Path.cwd().resolve()
    if output.is_relative_to(root) or any(output.iterdir()):
        raise SystemExit('choose a new empty working directory')
    stdlib=Path(os.__file__).resolve().parent
    python=Path(sys.executable).resolve()
    destinations={output/'report.json',output/'run.json'}
    dependencies={python,Path('/lib/x86_64-linux-gnu/libc.so.6').resolve(),
                  Path('/lib64/ld-linux-x86-64.so.2').resolve()}
    accessed=set()
    def audit(event,args):
        if event.startswith(('socket.','subprocess.','os.exec','os.spawn','os.fork','os.posix_spawn',
                             'os.system','os.remove','os.rename','os.link','os.symlink','os.mkdir','os.chmod')):
            raise RuntimeError(event)
        if event=='ctypes.dlopen' and args[0] and Path(args[0]).resolve()!=root/'decoder.so':
            raise RuntimeError('unapproved library')
        if event not in ('open','os.listdir','os.scandir') or isinstance(args[0],int):
            return
        path=Path(args[0] or '.').resolve()
        if path in destinations:
            return
        if event=='open' and args[2] & (os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC):
            raise RuntimeError('unexpected write '+str(path))
        if path.is_relative_to(root):
            accessed.add(path)
        elif path not in dependencies and not path.is_relative_to(stdlib):
            raise RuntimeError('unexpected read '+str(path))
    sys.addaudithook(audit)
    seal=json.loads((root/'seal.json').read_bytes())
    if (digest(root/'manifest.json')!=seal['sha256'] or digest(root/'freeze.json')!=seal['freeze']
        or any((root/f).stat().st_mode & 0o222 for f in ['seal.json','manifest.json'])):
        raise ValueError('manifest identity')
    inventory=json.loads((root/'manifest.json').read_bytes())
    seen=set()
    for f in root.rglob('*'):
        if f.is_symlink():
            raise ValueError('unexpected link')
        if not f.is_file():
            continue
        name=str(f.relative_to(root))
        if name in ('manifest.json','seal.json'):
            continue
        if f.stat().st_mode & 0o222 or inventory.get(name)!=[f.stat().st_size,digest(f)]:
            raise ValueError('evidence mismatch '+name)
        seen.add(name)
    if seen!=set(inventory):
        raise ValueError('missing evidence '+str(sorted(set(inventory)-seen)[:4]))
    if len(seen)!=seal['files']:
        raise ValueError('inventory count')
    for name in ['freeze.json']:
        control=json.loads((root/name).read_bytes())
        for f,record in control['files'].items():
            if inventory.get(f)!=record:
                raise ValueError('tool or input changed '+f)
    deps={str(p):digest(p) for p in dependencies}
    if control['dependencies']!=deps or control['python']!=sys.version:
        raise ValueError('review runtime changed')
    sys.path[:0]=[str(root/'tools/fault'),str(root/'tools/matrix'),str(root/'tools/d1'),str(root/'tools/static')]
    from result import review
    report=review(root,seal['sha256'])
    with (output/'report.json').open('x') as out:
        json.dump(report,out,sort_keys=True,ensure_ascii=False,separators=(',',':'))
        out.write('\n')
    record=dict(manifest=seal['sha256'],files=len(seen),read_paths=len(accessed),
                report=digest(output/'report.json'),dependencies=deps,python=sys.version,
                decoder=digest(root/'decoder.so'),network=False,children=False)
    (output/'run.json').write_text(json.dumps(record,indent=2,sort_keys=True)+'\n')
    print(record['report'],len(report['requests']),'requests')

if __name__=='__main__':
    main()

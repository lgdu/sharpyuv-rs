#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Read-only closure of capture artifacts. Report and export are separate."""
import os
from pathlib import Path
import sys
import time
from prepare_native import sha,copy,read,files,put,need

here=Path(__file__).resolve().parent
e=Path(sys.argv[1]).resolve()
if sys.argv[2]=='raw':
    need(read(e/'approval.json')['inputs']==files(e/'pre'),'frozen inputs')
    for block in ('functional','noise','main','repeat'):
        need((e/'raw'/block/'after.json').exists(),'incomplete block')
    manifest=files(e)
    links={str(f.relative_to(e)):os.readlink(f) for f in e.rglob('*') if f.is_symlink()}
    put(e/'manifest.json',manifest)
    put(e/'seal.json',dict(manifest=sha(e/'manifest.json'),approval=sha(e/'approval.json'),
        lock=sha(e/'lock.json'),files=len(manifest),links=links,closed=time.time_ns(),
        layout='raw/<block>/<grade>/<run-id>.z + request index, content-addressed raw/blobs',
        native=read(e/'approval.json')['architecture']))
    for f in e.rglob('*'):
        if f.is_file() and not f.is_symlink():
            f.chmod(f.stat().st_mode & ~0o222)
    print('raw',sha(e/'seal.json'))
elif sys.argv[2]=='reader':
    reader=e.parent/'reader'
    for name in ('replay_native.py','confirm.py','compare_native.py'):
        copy(here/name,reader/name)
    put(e.parent/'reader.json',dict(seal=sha(e/'seal.json'),files=files(reader),
        python=sys.version,interpreter=sha(Path(sys.executable)),created=time.time_ns()))
    for f in reader.iterdir():
        f.chmod(0o444)
    (e.parent/'reader.json').chmod(0o444)
    print('reader',sha(e.parent/'reader.json'))

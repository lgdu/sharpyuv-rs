# SPDX-License-Identifier: BSD-3-Clause
"""Freeze the v0.7.3 export repair separately from the immutable acquisition."""
from pathlib import Path
import shutil
import sys
import time

here=Path(__file__).resolve().parent
sys.path.insert(0,str(here))
from prepare import need,put,sha,tree

if __name__=='__main__':
    root=Path(sys.argv[1]).resolve()
    e=root/'evidence'
    source=sha(e/'manifest.json')
    previous=sha(e/'approval.json')
    need(source=='9abec3bf8663d783248687566b366c93f3ec91d953af1f6424b27d0e62072264' and
         previous=='05ab6dfe7e669b8b7cb8d61e293dde515889d6e63984920384645e884ecd0c51','unknown acquisition')
    target=root/'reviewer'
    target.mkdir()
    for p in (e/'noise').iterdir():
        patch=p.name in {'noise_rules.py','replay.py','sign.py','run.sh','pack.sh','verify.sh'}
        shutil.copy(here/p.name if patch else p,target/p.name)
    shutil.copy(sys.argv[2],target/'export.log')
    put(target/'approval.json',dict(version='M3-AA-review-0.7.4',source=source,previous=previous,
        ns=time.time_ns(),files=tree(target),python=sys.version,freeze=sha(Path(__file__)),
        reason='Keep post-F1-gate in evidence only. Check the exact timed roster before exporting F3.'))
    for p in target.iterdir():
        p.chmod(0o444)
    print(sha(target/'approval.json'))

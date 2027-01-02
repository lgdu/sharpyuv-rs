# SPDX-License-Identifier: BSD-3-Clause
"""Pin supplemental cross-check and presentation files before either reporting run."""
from pathlib import Path
import hashlib
import json
import shutil
import sys
import time

here=Path(__file__).resolve().parent
NAMES=('freeze_export.py','controls_ab.py','crosscheck.py','export_ab.py','run.sh','pack.sh','verify.sh')


def sha(f):
    return hashlib.sha256(f.read_bytes()).hexdigest()


def measure(folder):
    return dict(files={k:[(folder/k).stat().st_size,sha(folder/k)] for k in NAMES},
                capture=sha(folder.parent/'evidence/approval.json'),python=sys.version,program=sys.executable,
                version='M3-F3-export-1')


if __name__=='__main__':
    if len(sys.argv)>1:
        dest=Path(sys.argv[1]).resolve()/'audit'
        dest.mkdir()
        for k in NAMES:
            shutil.copy(here/k,dest/k)
        data=dict(measure(dest),ns=time.time_ns())
        with (dest/'approval.json').open('x') as f:
            json.dump(data,f,sort_keys=True,separators=(',',':'))
            f.write('\n')
        for f in dest.iterdir():
            f.chmod(0o444)
        print('export',sha(dest/'approval.json'))
    else:
        approval=json.loads((here/'approval.json').read_bytes())
        ns=approval.pop('ns')
        if (not isinstance(ns,int) or approval!=measure(here) or
                set(f.name for f in here.iterdir())!=set(NAMES)|{'approval.json'} or
                any(f.is_symlink() or f.stat().st_mode&0o222 for f in here.iterdir())):
            raise ValueError('export tool drift')

#!/usr/bin/env python3
"""Close raw files before analysis. This step does not compute any performance metric."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from standalone import digest, inventory, write

work = Path(sys.argv[1]).resolve()
base = Path(__file__).resolve().parent
raw = work / 'data'
if sys.argv[2] == 'inputs':
    for path in raw.rglob('*'):
        if path.is_file():
            path.chmod(0o555 if os.access(path, os.X_OK) else 0o444)
    files = inventory(raw)
    write(work / 'manifest.json', files)
    write(work / 'seal.json', dict(manifest=digest(work / 'manifest.json'), count=len(files),
          closed=time.time_ns(), units='jsonl file + 1-based row + 0-based request index',
          shared='planes by matrix/sample, one byte-identical WebP per photo, bridge by digest',
          scope='M3 §6 supplementary measurements. No new deployment grades or F3 verdicts.'))
    print('seal', digest(work / 'seal.json'))
elif sys.argv[2] == 'reader':
    reader = work / 'reader'
    reader.mkdir()
    for name in ['seal.py', 'pixels.c', 'replay.py']:
        shutil.copyfile(base / name, reader / name)
    cc = '/usr/bin/cc'
    cmd = [cc, '-Wall', '-Wextra', '-Werror', '-std=c11', '-O2', 'pixels.c', '-o', 'pixels']
    subprocess.run(cmd, check=True, cwd=reader)
    write(work / 'reader.json', dict(files=inventory(reader), gcc=digest(cc), command=cmd,
          python=sys.version, interpreter=digest(sys.executable), created=time.time_ns(),
          rule='per-image 12-sample median, paired wall-time ratios, equal photo weights; descriptive'))
    print('reader', digest(work / 'reader.json'))
else:
    sys.exit('expected inputs or reader')

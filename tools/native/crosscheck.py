#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""A CPU-independent recount after native replay. Never load a captured ELF."""
import csv
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys


def require(ok, why):
    if not ok:
        raise ValueError(why)


def read(p):
    return json.loads(p.read_bytes())


def sha(p):
    with p.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def manifest(root):
    files = {}
    links = {}
    for f in root.rglob('*'):
        name = str(f.relative_to(root))
        if f.is_symlink():
            links[name] = os.readlink(f)
        elif f.is_file():
            require(f.stat().st_mode & 0o222 == 0, 'writable file '+name)
            files[name] = [f.stat().st_size, sha(f)]
    return files, links


def check(payload, delivery, out):
    e = payload/'run'
    pinned = read(payload/'reader.json')
    require((payload/'approved').read_text().strip() == sha(payload/'reader.json'), 'reader pin')
    require(manifest(payload/'reader') == (pinned['files'], {}), 'tool inventory')
    require(sha(e/'seal.json') == pinned['seal'], 'seal')
    seal = read(e/'seal.json')
    require(sha(e/'manifest.json') == seal['manifest'], 'raw manifest')
    files, links = manifest(e)
    del files['seal.json'], files['manifest.json']
    require(len(files)==seal['files'] and files==read(e/'manifest.json') and links==seal['links'],
            'raw inventory')
    require(sha(e/'lock.json')==seal['lock'] and sha(e/'approval.json')==seal['approval'], 'gates')
    cfg = read(e/'approval.json')
    arch = cfg['architecture']
    require(arch == seal['native'] == cfg['machine']['uname'][4], 'machine')
    tools = Path(__file__).resolve().parent
    for tool in ('confirm.py', 'compare_native.py'):
        require(sha(tools/tool)==sha(payload/'reader'/tool), 'recount tool drift')
    out.mkdir()
    def cmd(name,*args):
        return subprocess.check_output([sys.executable, '-IBS', str(tools/name), *args],
            cwd=out, env={'LC_ALL':'C','PATH':'/nonexistent'})
    cmd('confirm.py',e)
    # First publication and native receipts are opened only after the separate recount.
    native = read(delivery/'receipt.json')
    require(native['differences']==[] and native['first']==native['replay']
            and native['manifest']==seal['manifest'] and native['architecture']==arch, 'native replay')
    for name,h in native['first'].items():
        require(sha(delivery/'first'/name)==h,name)
    require(sha(out/'independent.json')==sha(delivery/'independent.json')==native['independent'],
            'independent block scores')
    scores = read(out/'independent.json')
    with (delivery/'first/verdicts.csv').open() as f:
        for row in csv.DictReader(f):
            observed=scores[row['grade']].pop(row['key'])
            expected=[int(row['threshold_ppm']),float(row['main_pct']),
                      float(row['repeat_pct']),row['verdict']]
            require(observed==expected,'verdict drift')
    require(not any(scores.values()),'missing scores')
    print(json.dumps(dict(run=native['run'], native=arch, recount_machine=os.uname().machine,
                          checked=native['checked'], files=len(files), links=len(links),
                          manifest=seal['manifest'], independent=sha(out/'independent.json'),
                          differences=[]),indent=2))


if __name__=='__main__':
    check(*(Path(x).resolve() for x in sys.argv[1:]))

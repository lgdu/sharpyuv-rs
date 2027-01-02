# SPDX-License-Identifier: BSD-3-Clause
"""Keep preflight, supplemental replay tooling, raw records and final receipts separate."""
import json
from pathlib import Path
import shutil
import sys
from offline import digest

HERE=Path(__file__).resolve().parent
MODULES=['archive','identity','negative','observed','result','rules','seal','offline']

def save(path,obj):
    with path.open('x') as file:
        json.dump(obj,file,indent=2,sort_keys=True)
        file.write('\n')
    path.chmod(0o444)

def snapshot(base,tree):
    return {str(f.relative_to(base)):[f.stat().st_size,digest(f)] for f in sorted(tree.rglob('*')) if f.is_file()}

def lock(e):
    reader=e/'reader'
    reader.mkdir()
    for module in MODULES:
        p=reader/(module+'.py')
        shutil.copyfile(HERE/p.name,p)
        p.chmod(0o444)
    dependencies={Path(sys.executable).resolve(),Path('/lib/x86_64-linux-gnu/libc.so.6').resolve(),
                  Path('/lib64/ld-linux-x86-64.so.2').resolve()}
    save(e/'reader.json',dict(files=snapshot(e,reader),dependencies={str(p):digest(p) for p in dependencies},
                              version='0.7-matrix-replay-1',python=sys.version))
    print('reader',digest(e/'reader.json'))

def seal(e):
    inventory=snapshot(e,e)
    for config in ['freeze.json','reader.json']:
        for f,entry in json.loads((e/config).read_bytes())['files'].items():
            if entry!=inventory.get(f):
                raise ValueError('changed before sealing '+f)
    for path in inventory:
        p=e/path
        p.chmod(p.stat().st_mode & ~0o222)
    save(e/'manifest.json',inventory)
    save(e/'seal.json',dict(sha256=digest(e/'manifest.json'),files=len(inventory),
                            reader=digest(e/'reader.json'),freeze=digest(e/'freeze.json')))
    print('seal',digest(e/'manifest.json'),len(inventory))

def compare(root,first,again,receipt):
    sys.path[:0]=[str(root/'reader'),str(root/'tools/matrix')]
    from negative import reject,same_report
    from screen import read
    a=first/'report.json'
    b=again/'report.json'
    current=read(b)
    first_report=read(a)
    same_report(first_report,current)
    same_report(a.read_bytes(),b.read_bytes())
    rejection={}
    group=first_report['summary']['groups']['aarch64-D2']
    group['status'][0]='changed after capture'
    reject(rejection,'modified-first-report','report mismatch',same_report,first_report,current)
    seal=read(root/'seal.json')
    runs=[read(directory/'run.json') for directory in [first,again]]
    for run in runs:
        if run['report']!=digest(b) or run['manifest']!=seal['sha256'] or run['files']!=seal['files']:
            raise ValueError('different replay or inventory')
    result=dict(manifest=seal['sha256'],first=digest(a),replay=digest(b),differences=[],
                requests=len(current['requests']),negative=rejection,
                verdict='matrix replay verified',release='outside this slice')
    result['id']='M2-'+result['manifest'][:12]+'-'+result['first'][:12]
    save(receipt,result)
    print(result['id'],result['verdict'])

if __name__=='__main__':
    op=sys.argv[1]
    args=[Path(v).resolve() for v in sys.argv[2:]]
    {'lock':lock,'seal':seal,'compare':compare}[op](*args)

# SPDX-License-Identifier: BSD-3-Clause
"""Derive the experiment only from the signed A/A package. No build or link step."""
from copy import deepcopy
from pathlib import Path
import hashlib
import json
import shutil
import sys

LOCK='278f8a3252d676f1c91db8664b48b72892dcc248e6c8666ba469bcd4fe7e0026'
RECEIPT='ccdbfc6e5aac03875999277847c436f07a005d1c81872e2f4bfdd48f0b6f33e0'
MANIFEST='9abec3bf8663d783248687566b366c93f3ec91d953af1f6424b27d0e62072264'
BLOCKS=('main','repeat')
ARCHES=('x86_64','aarch64')
GRADES=('D1','D2','S1')


def need(ok,msg):
    if not ok:
        raise ValueError(msg)


def sha(f):
    with f.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def read(f):
    return json.loads(f.read_bytes())


def put(f,x):
    f.parent.mkdir(parents=True,exist_ok=True)
    with f.open('x') as out:
        json.dump(x,out,sort_keys=True,separators=(',',':'),allow_nan=False)
        out.write('\n')


def chain(origin):
    need(sha(origin/'receipt.json')==RECEIPT and sha(origin/'f3-lock.json')==LOCK and
         sha(origin/'evidence/manifest.json')==MANIFEST,'unrecognized predecessor')
    receipt=read(origin/'receipt.json')
    cfg=read(origin/'f3-lock.json')
    need(cfg['source']==receipt['manifest']==MANIFEST and not receipt['differences'] and
         cfg['B_timing'] is None and receipt['components']['aa/f3-lock.json']['replay']==LOCK and
         sha(origin/'reviewer/approval.json')==receipt['review_approval'],'parent chain')
    return cfg


def derive(original,cases):
    source={j['id']:j for j in original}
    for j in original:
        if j['phase']!='AA':
            yield j
            continue
        # Keep the frozen LR/RL schedule. The right slot gets B in every pair.
        side=j['stage'][3:]
        need(side in ('left','right'),'unknown slot')
        p='A' if side=='left' else 'B'
        mode=j['mode']
        ref=p+'-F1-'+mode
        run=deepcopy(source[ref])
        case=cases[mode]
        need(run['exe']==case['references'][ref]['program'] and
             len(case['sequence'])==case['references'][ref]['requests'],'functional reference')
        uid=j['id'].replace('-AA-','-F3-')
        run.update(id=uid,stage=j['stage'],phase='F3',argv=j['argv'][:-1]+[j['argv'][-1].replace(j['id'],uid)])
        need(run['argv'][0]==source[ref]['argv'][0],'consumer path')
        yield run


def substitute(text,old,new):
    need(text.count(old)==1,'unexpected parent adapter '+old)
    return text.replace(old,new)


def prepare(root):
    e=root/'evidence'
    origin=root/'origin'
    old=origin/'evidence'
    cfg=chain(origin)
    for a in ARCHES:
        for g in GRADES:
            name=a+'-'+g
            original=read(old/'expected'/(name+'.json'))
            put(e/'expected'/(name+'.json'),list(derive(original,cfg['groups'][name]['cases'])))
    shutil.copytree(Path(__file__).resolve().parent,e/'f3',ignore=shutil.ignore_patterns('__pycache__'))
    harness=e/'harness'
    for f in ('d1/observe.py','matrix/guest.py','matrix/affinity.py','matrix/init'):
        (harness/f).parent.mkdir(parents=True,exist_ok=True)
        shutil.copy(old/'harness'/f,harness/f)
    vm=(old/'harness/matrix/vm.py').read_text()
    vm=substitute(vm,"    arm=arch=='aarch64'","    plans=e/'expected'\n    e=e.parent/'origin/evidence'\n    arm=arch=='aarch64'")
    vm=substitute(vm,"e/'expected'/","plans/")
    (harness/'matrix/vm.py').write_text(vm)
    code=(old/'harness/matrix/batch.py').read_text()
    code=substitute(code,"if phase=='AA':","if phase=='F3':")
    # Linux MAKE_PROCESS_CPUCLOCK(pid, CPUCLOCK_SCHED) in single-threaded F1 only. Query CPU time of the stopped target, not GDB.
    code=substitute(code,'last=\'A\'',"""def profile():
    pid=obs.inferior.pid
    before=now()
    cpu=time.clock_gettime_ns((~pid << 3) | 2)
    index=len(obs.trace['events'])
    original()
    for event in obs.trace['events'][index:]:
        event.update(cpu_pid=pid,cpu_ns=cpu,cpu_read=before)


last='A'""")
    code=substitute(code,'            obs.record=original','''            obs.record=original
            if stage in ('A','B') and phase=='F1' and item['mode']!='duo':
                obs.record=profile''')
    (harness/'matrix/batch.py').write_text(code)
    for f in harness.rglob('*.py'):
        compile(f.read_bytes(),str(f),'exec')


if __name__=='__main__':
    prepare(Path(sys.argv[1]).resolve())

# SPDX-License-Identifier: BSD-3-Clause
"""Freeze tools before collection and records before either report. Compare only afterwards."""
from pathlib import Path
import json
import os
import shutil
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE),str(HERE.parent),str(HERE.parent/'d1'),str(HERE.parent/'static')]
from spec import read, write, need, digest, MACHINES, ROOTS
import cases
import identity
import result


def snapshot(base):
    return {str(f.relative_to(base)):identity.file_id(f) for f in sorted(base.rglob('*')) if f.is_file()}


def save(path,value):
    write(path,value)
    path.chmod(0o444)


def matches(expected,actual):
    for name,entry in expected.items():
        need(actual.get(name)==entry,'changed '+name)


def freeze(e):
    files = [*HERE.glob('*.py'),HERE/'init',HERE.parent/'static/s_link.py']
    files.extend(HERE.parent/'d1'/(n+'.py') for n in ('calibration','capture','upstream','review'))
    cases.catalog(read(e/'cases.json'))
    vm = {}
    binaries = [shutil.which(name) for name in ('cpio','readelf','nm','find','tar','bash')]
    binaries += ['/usr/bin/cc','/usr/bin/ld','/workspace/arch/armcc',
                 '/workspace/arch/host/usr/bin/aarch64-linux-gnu-gcc-14',sys.executable]
    for arch,(_,name) in MACHINES.items():
        d = e/arch
        b = read(d/'build.json')
        identity.verify_build(d,b)
        need(b['compiler']==digest(b['cc']),'compiler identity')
        parent = Path('/workspace/m2')/name
        meta = read(parent/'raw/vm.json')
        command = meta['command']
        binaries += [command[0],command[command.index('-kernel')+1]]
        if '-bios' in command:
            binaries.append(command[command.index('-bios')+1])
        vm[arch] = dict(version=meta['qemu'],interpreter=digest(parent/'initrd/usr/bin/python3'),
                        mode='TCG',cpu=command[command.index('-cpu')+1],
                        runtime=digest(parent/'initrd/expected.json'))
        for grade in ROOTS:
            result.coverage([(j['stage'],j['phase'],j['who']) for j in read(d/(grade+'.json'))
                             if j['mode']=='grid'],grade)
    for name in ('c_client.c','c_grid.py'):
        need(digest(HERE.parent/name)==digest(e/'tools'/name),'changed client after compilation')
    if (e/'p1-manifest.json').is_file():
        files.append(HERE.parent/'d1/p1_inputs.py')
    for f in files:
        dst = e/'tools'/f.relative_to(HERE.parent)
        dst.parent.mkdir(exist_ok=True)
        shutil.copyfile(f,dst)
    dependencies = {Path(sys.executable).resolve(),Path('/lib/x86_64-linux-gnu/libc.so.6').resolve(),
                    Path('/lib64/ld-linux-x86-64.so.2').resolve()}
    inv = snapshot(e)
    save(e/'freeze.json',dict(version=('v0.7-m3-p1-grid-1' if (e/'p1-manifest.json').is_file() else 'v0.7-m2-grid-1'),time_ns=time.time_ns(),files=inv,vm=vm,
         dependencies={str(p):digest(p) for p in dependencies},python=sys.version,
         binaries={p:digest(p) for p in binaries},
         scope='Linux ELF64 glibc direct C only. F1 tracefs. F2 unregistered. No F3.',
         rules='Ordered independent keys, caller triplets and all F1 addresses, returns and inputs. '
               'Exact equality of matrix, active Y/U/V and padding. No omitted report fields.',
         parents={name:Path('/workspace/'+name+'.tar.sha256').read_text().split()[0]
                  for name in ('m1-linux-architectures','m2-d2-linux')}))
    for name in inv:
        path = e/name
        path.chmod(path.stat().st_mode & ~0o222)
    print('freeze',digest(e/'freeze.json'))


def collect(e,work):
    out = e/'raw'
    out.mkdir()
    for arch in MACHINES:
        for grade in ROOTS:
            vm = work/(arch+'-'+grade)
            need('Grid exit=0' in (vm/'console.log').read_text() and not read(vm/'plan.json')['pilot'],'incomplete')
            run = out/vm.name
            run.mkdir()
            for f in ('plan.json','vm.json','console.log'):
                shutil.copyfile(vm/f,run/f)
            shutil.copytree(vm/'results',run/'results')


def seal(e):
    lock = read(e/'freeze.json')
    index = {}
    for arch in MACHINES:
        for grade in ROOTS:
            vm = e/'raw'/(arch+'-'+grade)
            result.environment(e,e/arch,vm,arch,grade,lock)
            for j in read(vm/'plan.json')['jobs']:
                f = vm/'results'/j['id']
                index[str(f.relative_to(e))] = dict(id=j['id'],mode=j['mode'],stage=j['stage'],phase=j['phase'],
                    requests={'grid':'1..1152','skip':'1..1152','reject':'1','known':'1..2'}.get(j['mode'],
                              'caller IDs from stdout'),files=sorted(x.name for x in f.iterdir()))
    save(e/'index.json',index)
    inventory = snapshot(e)
    matches(lock['files'],inventory)
    for name in inventory:
        f = e/name
        f.chmod(f.stat().st_mode & ~0o222)
    save(e/'manifest.json',inventory)
    save(e/'seal.json',dict(files=len(inventory),sha256=digest(e/'manifest.json'),freeze=digest(e/'freeze.json')))
    print('seal',digest(e/'manifest.json'),len(inventory))


def same(a,b):
    need(a==b,'report mismatch')


def compare(e,first,again,receipt):
    a,b = first/'report.json',again/'report.json'
    current,initial = read(b),read(a)
    same(initial,current)
    same(a.read_bytes(),b.read_bytes())
    seal = read(e/'seal.json')
    for file in (first,again):
        run = read(file/'run.json')
        need(run['report']==digest(b) and run['manifest']==seal['sha256']==current['manifest']
             and run['files']==seal['files'] and not run['network'] and not run['children'],'wrong replay')
    verdict = {}
    for label,g in current['groups'].items():
        need(g['status'][-1]=='replay pending','circular verdict')
        verdict[label] = g['status'][:-1]+['grid tools, controls and independent replay verified']
    initial['groups']['aarch64-D2']['status'][4]='changed'
    altered = cases.reject(same,'report mismatch',initial,current)
    rule = 'tools/grid/cases.py'
    tool = cases.reject(matches,'changed '+rule,read(e/'freeze.json')['files'],
                        {**read(e/'manifest.json'),rule:identity.file_id(e/'tools/c_grid.py')})
    data = dict(id='M2-grid-'+seal['sha256'][:12]+'-'+digest(b)[:12],manifest=seal['sha256'],
                freeze=seal['freeze'],first=digest(a),replay=digest(b),differences=[],
                controls=dict(altered_report=altered,wrong_tool=tool),groups=verdict,totals=current['totals'],
                scope=current['scope'],release='not assessed')
    save(receipt,data)
    print(data['id'])


if __name__=='__main__':
    {'freeze':freeze,'collect':collect,'seal':seal,'compare':compare}[sys.argv[1]](
        *(Path(a).resolve() for a in sys.argv[2:]))

# SPDX-License-Identifier: BSD-3-Clause
"""Freeze tools before collection and records before either report. Compare only afterwards."""
from pathlib import Path
import shutil
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE),str(HERE.parent/'matrix'),str(HERE.parent/'d1'),str(HERE.parent/'static')]
from spec import read, write, need, digest, ARCH, ROOTS
import ctypes
import controls
import provenance
from roster import decode
import result


def snapshot(base):
    return {str(f.relative_to(base)):[f.stat().st_size,digest(f)] for f in sorted(base.rglob('*')) if f.is_file()}


def save(path,value):
    write(path,value)
    path.chmod(0o444)


def matches(expected,actual):
    for name,entry in expected.items():
        need(actual.get(name)==entry,'changed '+name)


def freeze(e):
    files = [*HERE.glob('*.py'),*HERE.glob('*.c'),HERE/'common.h',HERE/'init',HERE.parent/'static/s_link.py']
    files.extend(HERE.parent/'d1'/(n+'.py') for n in ('calibration','capture','upstream','review','observe'))
    files.extend(HERE.parent/'matrix'/(n+'.py') for n in ('build','events','identity','planes','screen','roster'))
    result.input_triplet((e/'trio.rgba').read_bytes(),read(e/'inputs.json'))
    vm = {}
    binaries = [shutil.which(name) for name in ('cpio','readelf','nm','find','tar','bash')]
    binaries += ['/usr/bin/cc','/usr/bin/ld','/workspace/arch/armcc',
                 '/workspace/arch/host/usr/bin/aarch64-linux-gnu-gcc-14',sys.executable]
    for arch,name in ARCH.items():
        d = e/arch
        b,_ = provenance.verify(e,arch)
        need(b['compiler']==digest(read(d/'direct-compile.json')['argv'][0]),'compiler identity')
        parent = Path('/workspace/m2')/name
        meta = read(parent/'raw/vm.json')
        command = meta['command']
        binaries += [command[0],command[command.index('-kernel')+1]]
        if '-bios' in command:
            binaries.append(command[command.index('-bios')+1])
        need(command[command.index('-nic')+1]=='none' and command[command.index('-accel')+1]=='tcg',
             'isolated VM')
        need(digest(parent/'initrd/tools/d1/calibration.py')==digest(HERE.parent/'d1/calibration.py'),
             'guest calibration')
        vm[arch] = dict(version=meta['qemu'],interpreter=digest(parent/'initrd/usr/bin/python3'),
                        mode='TCG',cpu=command[command.index('-cpu')+1],cpio=shutil.which('cpio'),
                        gdb=digest(parent/'initrd/usr/bin/gdb'),python=sys.version,
                        template=[x.replace(str(parent),'{run}').replace('quiet panic=-1','quiet panic=-1 FaultVM=1')
                                  for x in command])
        for grade in ROOTS:
            jobs=read(d/(grade+'.json'))
            for stage in {j['stage'] for j in jobs}:
                controls.coverage([(j['phase'],j['entry'],j['mode']) for j in jobs if j['stage']==stage],stage)
    (e/'tools').mkdir()
    if (e/'p1-manifest.json').is_file():
        files.append(HERE.parent/'d1/p1_inputs.py')
    for f in files:
        dst = e/'tools'/f.relative_to(HERE.parent)
        dst.parent.mkdir(exist_ok=True)
        shutil.copyfile(f,dst)
    dependencies = {Path(sys.executable).resolve(),Path('/lib/x86_64-linux-gnu/libc.so.6').resolve(),
                    Path('/lib64/ld-linux-x86-64.so.2').resolve()}
    inv = snapshot(e)
    save(e/'freeze.json',dict(version='v0.7-m3-fault-1' if (e/'p1-manifest.json').exists() else 'v0.7-m2-fault-2',time_ns=time.time_ns(),files=inv,vm=vm,
         dependencies={str(p):digest(p) for p in dependencies},python=sys.version,
         binaries={p:digest(p) for p in binaries},
         scope='§4.4 only. Linux glibc x86-64 Haswell-noTSX and AArch64 cortex-a72 in TCG. '
               'F1/F2 normal and invalid. FI separate allocation and forced propagation. No F3 or scan claim.',
         rules='Three new images in one process. Force only request 2. Require observed provider and caller '
               'returns, actual NULL, OOM mapping, no ordinary path, exact planes, WebP and decoded RGBA '
               'against A for corresponding successful inputs. No normalization or exclusions.',
         decoder=dict(sha256=digest(e/'decoder.so'),format='RGBA',stride=20,width=5,height=5),
         parents={name:Path('/workspace/'+name+'.tar.sha256').read_text().split()[0]
                  for name in ('m1-linux-architectures','m2-d2-linux','m2-matrix-linux')}))
    for name in inv:
        path = e/name
        path.chmod(path.stat().st_mode & ~0o222)
    print('freeze',digest(e/'freeze.json'))


def collect(e,work):
    matches(read(e/'freeze.json')['files'],snapshot(e))
    decoder=ctypes.CDLL(str(e/'decoder.so'))
    out = e/'raw'
    out.mkdir()
    for arch in ARCH:
        for grade in ROOTS:
            vm = work/(arch+'-'+grade)
            need('Fault exit=0' in (vm/'console.log').read_text() and not read(vm/'plan.json')['pilot'],'incomplete')
            run = out/vm.name
            run.mkdir()
            for f in ('plan.json','vm.json','console.log'):
                shutil.copyfile(vm/f,run/f)
            shutil.copytree(vm/'results',run/'results')
            for f in (run/'results').glob('*-encode-*/files/*.bin'):
                path=f.parent.parent/'decoded'/f.stem
                path.parent.mkdir(exist_ok=True)
                with path.open('xb') as stream:
                    stream.write(decode(f.read_bytes(),5,5,decoder))


def seal(e):
    lock = read(e/'freeze.json')
    index = {}
    for arch in ARCH:
        for grade in ROOTS:
            vm = e/'raw'/(arch+'-'+grade)
            result.environment(e,e/arch,vm,arch,grade,lock)
            for j in read(vm/'plan.json')['jobs']:
                f = vm/'results'/j['id']
                index[str(f.relative_to(e))] = result.index_entry(j,f)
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
             and run['decoder']==digest(e/'decoder.so') and run['files']==seal['files'] and not run['network'] and not run['children'],'wrong replay')
    verdict = {}
    for label,g in current['groups'].items():
        need(g['status'][-1]=='replay pending','circular verdict')
        verdict[label] = g['status'][:-1]+['§4.4 tools, controls and independent replay verified']
    initial['groups']['aarch64-D2']['status'][4]='changed'
    altered = controls.reject(same,'report mismatch',initial,current)
    rule = 'tools/fault/check.py'
    old = e/'tools/matrix/planes.py'
    tool = controls.reject(matches,'changed '+rule,read(e/'freeze.json')['files'],
                        {**read(e/'manifest.json'),rule:[old.stat().st_size,digest(old)]})
    data = dict(id='M2-fault-'+seal['sha256'][:12]+'-'+digest(b)[:12],manifest=seal['sha256'],
                freeze=seal['freeze'],first=digest(a),replay=digest(b),differences=[],
                controls=dict(altered_report=altered,wrong_tool=tool),groups=verdict,totals=current['totals'],
                scope=current['scope'],release='not assessed')
    save(receipt,data)
    print(data['id'])


if __name__=='__main__':
    {'freeze':freeze,'collect':collect,'seal':seal,'compare':compare}[sys.argv[1]](
        *(Path(a).resolve() for a in sys.argv[2:]))

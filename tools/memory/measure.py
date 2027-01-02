#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Acquire a Linux memory diagnostic. Use the M2 package as the baseline authority."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import zlib

HERE = Path(__file__).resolve().parent
WORK = Path('/workspace')
M2 = WORK / 'acceptance/m2-compatibility-linux'
PARENTS = {'x86_64': WORK/'m2/verified/x86/d1', 'aarch64': WORK/'arch/verified/arm-static/d1'}
SHARP = 'libsharpyuv.so.0.1.2'
WEB = 'libwebp.so.7.2.0'
QEMU = WORK / 'arch/host/usr/bin/qemu-aarch64'


def need(ok, msg):
    if not ok:
        raise ValueError(msg)


def digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def save(path, value):
    with path.open('x') as stream:
        json.dump(value, stream, indent=2, sort_keys=True)
        stream.write('\n')


def files(root):
    return {str(f.relative_to(root)): [f.stat().st_size, digest(f)]
            for f in sorted(root.rglob('*')) if f.is_file()}


def plan(arch):
    samples = [[5, 5, 9, 1, 1, 1], [5, 5, 0, 0, 1, 0], [5, 5, 0, 1, 1, 0],
               [17, 5, 11, 0, 1, 0], [35, 13, 7, 1, 1, 0], [127, 129, 0, 1, 1, 0],
               [257, 259, 13, 0, 1, 0], [257, 259, 0, 0, 1, 0]]
    if arch == 'x86_64':
        samples += [[8000, h, 0, 0, 0, 0] for h in (64, 512, 3000, 6000)]
        samples += [[w, 512, 0, 0, 0, 0] for w in (512, 1000, 2000, 4000)]
        samples += [[8000, 512, 19, 0, 0, 0]]
    return samples


def run(args, cwd):
    return subprocess.check_output(args, cwd=cwd, text=True, stderr=subprocess.STDOUT)


def prepare(e):
    e.mkdir()
    (e/'blobs').mkdir()
    (e/'tools').mkdir()
    for name in ['measure.py', 'probe.c']:
        shutil.copyfile(HERE/name, e/'tools'/name)
    for f in ['receipt.json', 'report.json']:
        shutil.copyfile(M2/f, e/f)
    receipt = read(e/'receipt.json')
    need(digest(e/'report.json') == receipt['first'] == receipt['replay'] and not receipt['differences'],
         'M2 reports')
    for arch, root in PARENTS.items():
        a = e/arch
        a.mkdir()
        origin = read(e/'report.json')['origins'][arch]
        cc = '/usr/bin/cc' if arch == 'x86_64' else str(WORK/'arch/armcc')
        inc = root/'dynamic/include'
        libs = root/'dynamic/lib'
        need(digest(libs/WEB) == origin['shared'] and digest(root/'candidate/sdk.tar.gz') == origin['sdk'],
             'unapproved SDK or libwebp')
        for name in ['A', 'P0']:
            d = a/name
            d.mkdir()
            src = libs if name == 'A' else root/'candidate/sdk/lib'
            need(digest(src/SHARP) == origin['A' if name == 'A' else 'B'], 'provider')
            shutil.copyfile(src/SHARP, d/'libsharpyuv.so.0')
        shutil.copyfile(libs/WEB, a/'libwebp.so.7')
        commands = {}
        for client, link in [('direct', ['-lsharpyuv']), ('encode', ['-DENCODE', '-lwebp']),
                             ('options', ['-DOPTIONS', '-lsharpyuv']),
                             ('explicit', ['-DENCODE','-DEXPLICIT','-lwebp'])]:
            args = [cc, '-std=c11', '-Wall', '-Wextra', '-Werror', '-O2', '-fno-builtin',
                    '-I'+str(inc), '-I'+str(inc/'webp'), '../tools/probe.c',
                    '-L'+str(libs), '-Wl,-rpath-link,'+str(libs), *link, '-o', client]
            commands[client] = dict(argv=args, log=run(args, a), elf=run(['readelf', '-WdhV', client], a))
        save(a/'clients.json', dict(commands=commands, compiler=digest(cc), version=run([cc,'--version'], a),
             headers=files(inc), cases=plan(arch), qemu=None if arch == 'x86_64' else digest(QEMU)))
    (e/'cpuinfo').write_bytes(Path('/proc/cpuinfo').read_bytes())
    save(e/'base.json', dict(approved=files(e), time=time.time_ns(), platform=list(os.uname()),
                             affinity=sorted(os.sched_getaffinity(0)), python=sys.version))


def blob(e, data):
    key = hashlib.sha256(data).hexdigest()
    target = e/'blobs'/key
    if target.exists():
        need(zlib.decompress(target.read_bytes()) == data, 'blob identity')
    else:
        target.write_bytes(zlib.compress(data, 2))
    return [key, len(data)]


def collect(e, name):
    lock = read(e/('base.json' if name != 'P1' else 'candidate.json'))
    for key, value in lock['approved'].items():
        need(digest(e/key) == value[1], 'input '+key)
    for arch in PARENTS:
        a = e/arch
        d = a/name
        out = d/'runs'
        out.mkdir()
        for i, case in enumerate(read(a/'clients.json')['cases']):
            w, h, pad, alpha, pattern, fault = case
            for client in (('direct','encode','options','explicit') if fault else ('direct','encode')):
                uid = f'{i:02}-{client}'
                args = [str(a/client), *map(str, case)]
                env = {'LC_ALL':'C', 'LD_LIBRARY_PATH':str(d)+':'+str(a)}
                if arch == 'aarch64':
                    args = [str(QEMU), '-cpu', 'cortex-a72', '-L', str(WORK/'arch/guest'),
                            '-E', 'LD_LIBRARY_PATH='+env.pop('LD_LIBRARY_PATH'), *args]
                    env['LD_LIBRARY_PATH'] = str(WORK/'arch/host/usr/lib/x86_64-linux-gnu')
                start = time.time_ns()
                p = subprocess.run(args, env=env, capture_output=True)
                end = time.time_ns()
                (out/(uid+'.log')).write_bytes(p.stderr)
                need(p.returncode == 0, f'{arch} {name} {uid}: {p.stderr[-300:]}')
                stream = memoryview(p.stdout)
                n = (4*w+pad)*h
                length, remainder = divmod(len(stream)-n, 1+fault)
                need(not remainder and length > 0, 'raw client output')
                save(out/(uid+'.json'), dict(argv=args, env=env, start=start, end=end, status=p.returncode,
                     exe=digest(a/client), provider=digest(d/'libsharpyuv.so.0'), input=blob(e, stream[:n]),
                     output=[blob(e, stream[n+x*length:n+(x+1)*length]) for x in range(1+fault)]))
                print(arch, name, uid, w, h, length, flush=True)


if __name__ == '__main__':
    path = Path(sys.argv[2]).resolve()
    if sys.argv[1] == 'baseline':
        prepare(path)
        collect(path, 'A')
        collect(path, 'P0')
        save(path/'baseline.json', dict(files=files(path), end=time.time_ns()))
    elif sys.argv[1] == 'candidate':
        collect(path, 'P1')
    else:
        raise SystemExit('baseline or candidate')

#!/usr/bin/env python3
"""Additional native S1 comparison. No deployment verdicts or F3 reclassification."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import zlib

from standalone import BASE, LOCK, digest, inventory, pin, write

PARENT = '9abec3bf8663d783248687566b366c93f3ec91d953af1f6424b27d0e62072264'


def build(folder, parent):
    root = folder / 'native'
    root.mkdir()
    pin(0)
    manifest = BASE.parent / 'argb-noise/manifest.json'
    assert digest(manifest) == PARENT
    approved = json.loads(manifest.read_text())
    shutil.copyfile(manifest, root / 'parent.json')
    for name in ('measure.py', 'client.c', 'standalone.py'):
        shutil.copyfile(Path(__file__).with_name(name), root / name)
    libs = ['x86_64/libwebp.a', 'x86_64/A/libsharpyuv.a', 'x86_64/B/libsharpyuv.a']
    for key in approved:
        if key.startswith(('include/', 'scan/parents/x86_64/include/')) or key in libs:
            src = parent / key
            assert [src.stat().st_size, digest(src)] == approved[key]
            if key not in libs:
                (root / key).parent.mkdir(exist_ok=True, parents=True)
                shutil.copyfile(src, root / key)
    cc = '/usr/bin/cc'
    cmds = []
    def execute(cmd):
        p = subprocess.run(cmd, cwd=root, text=True, capture_output=True)
        cmds.append([cmd, p.returncode, p.stdout, p.stderr])
        if p.returncode:
            print(p.stderr)
            p.check_returncode()
        return p.stdout
    for variant in ('direct', 'alloc', 'webp', 'profile'):
        web = variant in ('webp', 'profile')
        defs = ['-DENCODE'] if web else []
        wraps = []
        if variant == 'profile':
            defs.append('-DATTRIBUTION')
            wraps = ['SharpYuvConvert']
        if variant == 'alloc':
            defs.append('-DALLOCATION')
            wraps = ['malloc', 'calloc', 'realloc', 'aligned_alloc', 'posix_memalign']
        obj = variant + '.o'
        execute([cc, '-Wall', '-Wextra', '-Werror', '-std=c11', '-O2', '-DNDEBUG',
                 '-I', 'scan/parents/x86_64/include', '-I', 'scan/parents/x86_64/include/webp',
                 '-I', 'include', *defs, '-c', 'client.c', '-o', obj])
        for side in 'AB':
            exe = variant + side
            inputs = [str(parent / libs[0])] if web else []
            inputs += [str(parent / libs[1 if side == 'A' else 2])]
            execute([cc, obj, *inputs, '-lm', *['-Wl,--wrap=' + sym for sym in wraps],
                     '-Wl,-Map=' + exe + '.map', '-o', exe])
            symbols = execute(['/usr/bin/nm', '--defined-only', exe])
            assert (' __wrap_' in symbols) == bool(wraps)
            assert all(' __wrap_' + sym + '\n' in symbols for sym in wraps)
            execute(['/usr/bin/ldd', exe])
    paths = [cc, sys.executable, '/usr/bin/nm', '/usr/bin/ldd', '/usr/bin/ld',
             '/lib/x86_64-linux-gnu/libc.so.6', '/lib/x86_64-linux-gnu/libm.so.6']
    write(root / 'build.json', dict(version=execute([cc, '--version']), commands=cmds,
          tools={p: digest(p) for p in paths}, libs={p: approved[p] for p in libs},
          python=sys.version))
    assert digest(folder / 'history/lock.json') == LOCK
    write(folder / 'native.json', dict(created=time.time_ns(), files=inventory(root),
          standalone=digest(folder / 'standalone.json'), parent=PARENT, arch='x86_64',
          score=False, mode='additional S1 descriptive only, independent physical vCPUs',
          direct=dict(cpu=2, inputs='historical', layouts=[0, 1, 2],
                      check='alloc AB x2', times=['AB', 'BA'], first=1, warmups=2, measured=4),
          webp=dict(cpu=3, inputs='photos', layout=3, check='profile AB x4', warmups=1,
                    measured=1, noisePairs=6, rounds=2, pairs=6, order=['AB', 'BA'])))
    print('frozen', digest(folder / 'native.json'), flush=True)


def run(folder, job):
    root = folder / 'native'
    spec = json.loads((folder / 'native.json').read_text())
    assert inventory(root) == spec['files']
    cpu = spec[job]['cpu']
    pin(cpu)
    scratch = folder.parent / 'scratch/x86_64'
    output = folder / job
    output.mkdir()
    inputs = folder / 'history'
    samples = json.loads((inputs / 'lock.json').read_text())['historical']['samples']
    pixels = json.loads((inputs / 'pixels.json').read_text())
    web = job == 'webp'
    if web:
        samples = [p for p in samples if p.get('photo')]
    log = (output / 'runs.jsonl').open('x')
    def launch(p, layout, variant, side, n, group, pair, create=False):
        name = p['name']
        exe = variant + side
        assert digest(root / exe) == spec['files'][exe][1]
        raw = scratch / (name + '.rgb')
        ref = scratch / (job + '.bin')
        transfer = {'srgb': 13, 'pq': 16, 'hlg': 18}[p['transfer']]
        cmd = ['./' + exe, p['width'], p['height'], p['input'], p['output'],
               *map(str, [layout, n, int(create), raw, ref, transfer, cpu,
                          *sum(pixels[name][0], [])])]
        start = time.monotonic_ns()
        child = subprocess.run(cmd, cwd=root, text=True, env={'LC_ALL': 'C'}, capture_output=True)
        log.write(json.dumps([group, pair, name, cmd, start, time.monotonic_ns(),
                              child.returncode, child.stdout, child.stderr]) + '\n')
        log.flush()
        if child.returncode:
            print(cmd, child.stderr)
            child.check_returncode()
        return ref
    def save(p, ref):
        (output / (p['name'] + '.z')).write_bytes(zlib.compress(ref.read_bytes(), 1))
    def verify(p):
        raw = scratch / (p['name'] + '.rgb')
        assert digest(raw) == pixels[p['name']][2]
    for p in samples:
        verify(p)
        ref = scratch / (job + '.bin')
        if ref.exists():
            ref.unlink()
        if web:
            for side in 'AB':
                launch(p, 3, 'profile', side, 4, 'profile', 0, side == 'A')
            save(p, ref)
            for i in range(6):
                for _ in 'LR':
                    launch(p, 3, 'webp', 'A', 2, 'noise', i)
        else:
            for layout in range(3):
                for side in 'AB':
                    launch(p, layout, 'alloc', side, 2, 'alloc', 0, not layout and side == 'A')
                if not layout:
                    save(p, ref)
                for pair, order in enumerate(('AB', 'BA')):
                    for side in order:
                        launch(p, layout, 'direct', side, 7, 'direct', pair)
        print(job, p['name'], digest(ref), flush=True)
    if web:
        log.flush()
        write(output / 'noise.json', dict(bytes=log.tell(), digest=digest(log.name),
              created=time.time_ns(), rules='paired medians per photo, no deployment inference'))
        for block in ('main', 'repeat'):
            for p in samples:
                verify(p)
                ref = scratch / 'webp.bin'
                ref.write_bytes(zlib.decompress((output / (p['name'] + '.z')).read_bytes()))
                for pair in range(6):
                    order = ('AB', 'BA')[pair % 2]
                    for side in order:
                        launch(p, 3, 'webp', side, 2, block, pair)
                print(block, p['name'], flush=True)
    log.close()
    assert inventory(root) == spec['files']


if __name__ == '__main__':
    folder = Path(sys.argv[1]).resolve()
    if sys.argv[2] == 'build':
        build(folder, Path(sys.argv[3]).resolve())
    else:
        run(folder, sys.argv[2])

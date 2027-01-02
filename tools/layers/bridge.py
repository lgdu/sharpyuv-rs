#!/usr/bin/env python3
"""Reuse the exact release callers, identical input bytes and request order."""
from pathlib import Path
import json
import shutil
import subprocess
import sys
import time

from measure import PARENT
from standalone import BASE, digest, inventory, pin, write

FORMAL = 'f28705375886f5d8096974881335f4d2dce4df6ed1d38f85dbf3aa7e256368a5'


def capture(folder, parent, f3):
    pin(0)
    root = folder / 'bridge'
    root.mkdir()
    lab = root / 'pre'
    lab.mkdir()
    shutil.copyfile(__file__, lab / 'bridge.py')
    manifest = folder / 'native/parent.json'
    assert digest(manifest) == PARENT
    approved = json.loads(manifest.read_text())
    def copy(src, key, target, index):
        assert [src.stat().st_size, digest(src)] == index[key]
        path = target / key
        path.parent.mkdir(exist_ok=True, parents=True)
        shutil.copy2(src, path)
    names = ['scan1', 'scan2', 'scan3', 'kodim01']
    modes = ['serial', 'bgra']
    inputs = ['inputs/' + name + '.rgba' for name in names]
    manifest = BASE.parent / 'argb-f3/manifest.json'
    assert digest(manifest) == FORMAL
    shutil.copyfile(manifest, lab / 'f3.json')
    sealed = json.loads(manifest.read_text())
    for key in [*inputs, 'noise/client.c', *['x86_64/' + s + '/' + e
                for s in 'AB' for e in ('webp', 'direct')], *[
                f'raw/x86_64-S1/{s}-F1-{mode}/receipt.json' for s in 'AB' for mode in modes]]:
        copy(parent / key, key, lab, approved)
    for key in sealed:
        parts = key.split('/')
        if len(parts) == 5 and parts[2] == 'x86_64-S1' and (
            (parts[3].startswith('p0') and parts[3].endswith(('-F3-serial', '-F3-bgra'))
             and parts[4] in ('stdout', 'timer.json', 'receipt.json')) or
            (parts[3].endswith('-F1-serial') and parts[4] == 'trace.json')):
            copy(f3 / key, key, lab / 'f3', sealed)
    spec = dict(created=time.time_ns(), cpu=0, files=inventory(lab),
                scope='same ELF, different execution environment, descriptive only',
                blocks=['check', 'noise', 'main', 'repeat'], pairs=6, modes=modes)
    write(root / 'plan.json', spec)
    print('frozen', digest(root / 'plan.json'), flush=True)
    data = root / 'runs.jsonl'
    with data.open('x') as f:
        for block in spec['blocks']:
            for i in range(1 if block == 'check' else 6):
                for side in ('AA' if block == 'noise' else ('AB', 'BA')[i % 2]):
                    for mode in modes:
                        exe = f'x86_64/{side}/' + ('webp' if mode == 'serial' else 'direct')
                        assert digest(lab / exe) == approved[exe][1]
                        tmp = folder.parent / 'scratch' / 'bridge.out'
                        cmd = [exe, mode, 'check' if block == 'check' else 'measure', *inputs, str(tmp)]
                        start = time.monotonic_ns()
                        p = subprocess.run(cmd, text=True, cwd=lab, capture_output=True,
                                           env={'LC_ALL': 'C'})
                        stop = time.monotonic_ns()
                        p.check_returncode()
                        sha = digest(tmp)
                        f.write(json.dumps([block, i, cmd, start, stop, p.returncode,
                                            p.stdout, p.stderr, sha]) + '\n')
                        f.flush()
                        ref = lab / 'raw/x86_64-S1' / (side + '-F1-' + mode) / 'receipt.json'
                        assert sha == json.loads(ref.read_text())['sha256']
                        if not (root / sha).exists():
                            shutil.copyfile(tmp, root / sha)
                        tmp.unlink()
            if block == 'noise':
                write(root / 'noise.json', dict(bytes=f.tell(), digest=digest(data),
                      created=time.time_ns(), rule='median paired ratio by sample and block'))
            print(block, 'ok', flush=True)
    assert inventory(lab) == spec['files']


if __name__ == '__main__':
    capture(*(Path(s).resolve() for s in sys.argv[1:]))

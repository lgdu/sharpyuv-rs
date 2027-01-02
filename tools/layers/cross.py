#!/usr/bin/env python3
"""AArch64 single-pass differential checks. No emulated time enters native ratios."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import zlib

from standalone import BASE, args, digest, inventory, pin, sha, write

HOOK = 'assert_eq!(stats.iterations, scalar_stats.iterations);'
DUMP = '''
        let mut f = std::fs::File::create(std::env::var_os("PLANES").unwrap()).unwrap();
        for plane in &reference.data {
            let bytes = unsafe { std::slice::from_raw_parts(plane.as_ptr().cast::<u8>(),
                                                        std::mem::size_of_val(&plane[..])) };
            std::io::Write::write_all(&mut f,bytes).unwrap();
        }'''


def capture(folder, parent):
    root = folder / 'arm'
    pre = root / 'pre'
    pre.mkdir(parents=True)
    hist = folder / 'history'
    shutil.copyfile(__file__, pre / 'cross.py')
    for filename in ('trials.csv', 'summary.csv', 'host.csv'):
        shutil.copyfile(BASE / 'docs/results/aarch64' / filename, pre / filename)
    diag = parent / 'scan/diagnostic/aarch64'
    lib = diag / 'libsharpyuv.rlib'
    c = parent / 'aarch64/A/libsharpyuv.a'
    runner = json.loads((diag / 'command.json').read_text())['runner']
    approved = json.loads((folder / 'native/parent.json').read_text())
    for x in [lib, c, diag / 'command.json']:
        assert digest(x) == approved[str(x.relative_to(parent))][1]
    cc = shutil.which('rustc')
    linker = '/workspace/arch/armcc'
    tools = [cc, linker, runner[0], sys.executable, os.environ['CROSS'], lib, c]
    cmds = []
    for name in ('oracle', 'webp'):
        source = (hist / 'tools' / (name + '.rs')).read_text()
        assert source.count(HOOK) == 1
        path = pre / (name + '.rs')
        path.write_text(source.replace(HOOK, HOOK + DUMP).replace('../src/gamma.rs',
                                                                  '../../history/src/gamma.rs'))
        cmd = [cc, '--edition=2024', '-Copt-level=3', '-Ccodegen-units=1', '-Dwarnings',
               '--target=aarch64-unknown-linux-gnu', '-L', 'native=' + str(c.parent),
               '-l', 'static=sharpyuv', '-l', 'm', '-l', 'pthread', '--extern',
               'sharpyuv=' + str(lib), path.name, '-o', name, '-Clinker=' + linker]
        subprocess.run(cmd, cwd=pre, check=True)
        cmds.append(cmd)
    pin(0)
    backend = subprocess.check_output([*runner, './oracle', 'backend'], cwd=pre, text=True)
    write(root / 'plan.json', dict(files=inventory(pre), tools={s: digest(s) for s in map(str, tools)},
          cpu=0, backend=backend.strip(), commands=cmds, runner=runner, created=time.time_ns(),
          target='both matrices check only, no AArch64 timings', standalone=digest(folder / 'standalone.json')))
    print('frozen', digest(root / 'plan.json'), backend.strip(), flush=True)
    scratch = folder.parent / 'scratch/x86_64'
    samples = json.loads((hist / 'lock.json').read_text())['historical']['samples']
    output = scratch / 'arm.bin'
    with (root / 'runs.jsonl').open('x') as log:
        for name in ('oracle', 'webp'):
            for p in samples:
                if name == 'webp' and not p['extra_WebP']:
                    continue
                sample = p['name']
                env = {'PLANES': str(output)}
                if p.get('photo'):
                    ppm = scratch / (sample + '.ppm')
                    assert digest(ppm) == p['photo']['ppm']
                    env['SHARP_PPM'] = str(ppm)
                cmd = [*runner, './' + name, 'check', *args(p)]
                start = time.monotonic_ns()
                child = subprocess.run(cmd, text=True, capture_output=True, env=env, cwd=pre)
                end = time.monotonic_ns()
                if child.returncode:
                    print(child.stderr)
                    child.check_returncode()
                data = output.read_bytes()
                output.unlink()
                log.write(json.dumps([name, sample, cmd, start, end, child.returncode, child.stdout,
                                      child.stderr, sha(data), len(data)]) + '\n')
                log.flush()
                if name == 'webp':
                    (root / (sample + '.z')).write_bytes(zlib.compress(data, 1))
                print(name, sample, child.stdout.strip(), flush=True)


if __name__ == '__main__':
    capture(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())

#!/usr/bin/env python3
"""Capture the historical worker and a WebP-matrix-only variant, pinned on Linux."""
import csv
import hashlib
import itertools
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import zlib

BASE = Path(__file__).resolve().parents[2]
LOCK = '278f8a3252d676f1c91db8664b48b72892dcc248e6c8666ba469bcd4fe7e0026'


def sha(data):
    return hashlib.sha256(data).hexdigest()


def digest(path):
    return sha(Path(path).read_bytes())


def write(path, obj):
    with path.open('x') as f:
        json.dump(obj, f, sort_keys=True, indent=2)
        f.write('\n')
    path.chmod(0o444)


def inventory(root):
    return {str(p.relative_to(root)): [p.stat().st_size, digest(p)]
            for p in sorted(root.rglob('*')) if p.is_file()}


def pin(cpu):
    os.sched_setaffinity(0, {cpu})
    assert os.sched_getaffinity(0) == {cpu}
    for var in ('LD_PRELOAD', 'LD_AUDIT', 'LD_LIBRARY_PATH', 'SHARP_PPM'):
        os.environ.pop(var, None)


def prepare(folder, parent, photos, arch, cpu):
    root = folder / 'history'
    root.mkdir(parents=True)
    for name in ('tools', 'src', 'inputs', 'bin', 'refs'):
        (root / name).mkdir()
    def copy(src, name):
        shutil.copyfile(src, root / name)
        assert digest(root / name) == digest(src)
    copy(BASE.parent / 'argb-noise/f3-lock.json', 'lock.json')
    assert digest(root / 'lock.json') == LOCK
    frozen = json.loads((root / 'lock.json').read_text())['historical']
    for path in ('tools/bench.py', 'tools/oracle.rs', 'tools/kodak.csv'):
        copy(BASE / path, path)
    copy(__file__, 'tools/standalone.py')
    for path in (BASE / 'src').rglob('*.rs'):
        assert digest(path) == digest(parent / 'scan/diagnostic' / path.relative_to(BASE))
        (root / path.relative_to(BASE)).parent.mkdir(exist_ok=True)
        copy(path, path.relative_to(BASE))
    for name in ('host.csv', 'summary.csv', 'trials.csv'):
        copy(BASE / 'docs/results' / arch / name, 'refs/' + name)
    assert digest(root / 'tools/bench.py') == frozen['generator']
    source = (root / 'tools/oracle.rs').read_text()
    line = 'let matrix = Matrix::from_kr_kb(kr, kb, output, Range::Limited).unwrap();'
    assert source.count(line) == 1
    (root / 'tools/webp.rs').write_text(source.replace(
        line, line + '\n            let _ = matrix; let matrix = Matrix::WEBP;'))
    hook = 'let (data, step, stride, offsets) = generate::<I>(c);'
    assert source.count(hook) == 1
    (root / 'tools/dump.rs').write_text(source.replace(hook, hook + """
    if mode == "dump" {
        assert_eq!((step, stride, offsets), (3, 3*c.w, [0,1,2]));
        let raw = unsafe { std::slice::from_raw_parts(data.as_ptr().cast::<u8>(),
                                                       std::mem::size_of_val(&data[..])) };
        std::fs::write(std::env::var_os("DUMP").unwrap(),raw).unwrap();
        println!("{:?}",c.matrix.0);
        return (0,0);
    }"""))
    diag = parent / 'scan/diagnostic' / arch
    lib = diag / 'libsharpyuv.rlib'
    c = parent / arch / 'A/libsharpyuv.a'
    info = json.loads((diag / 'command.json').read_text())
    assert digest(lib) == info['lib']
    cc = shutil.which('rustc')
    assert digest(cc) == info['rustc']
    runner = info['runner']
    build = []
    for name in ('oracle', 'webp', 'dump'):
        cmd = [cc, '--edition=2024', '-Copt-level=3', '-Ccodegen-units=1',
               '-Dwarnings', '--target=' + arch + '-unknown-linux-gnu',
               '-L', 'native=' + str(c.parent), '-l', 'static=sharpyuv', '-l', 'm',
               '-l', 'pthread', '--extern', 'sharpyuv=' + str(lib),
               'tools/' + name + '.rs', '-o', 'bin/' + name]
        cmd.extend(a for a in info['argv'] if a.startswith('-Clinker='))
        subprocess.run(cmd, cwd=root, check=True)
        build.append(cmd)
    pin(cpu)
    def run(cmd, **extra):
        return subprocess.check_output([*runner, *cmd], cwd=root,
                                       env=dict(os.environ, **extra), text=True).strip()
    matrices = {}
    scratch = folder.parent / 'scratch' / arch
    scratch.mkdir(parents=True, exist_ok=True)
    for p in frozen['samples']:
        name = p['name']
        assert p.get('photo') or p['recipe'] == digest(root / 'tools/oracle.rs')
        env = {}
        if p.get('photo'):
            rgba = (photos / (name + '.rgba')).read_bytes()
            assert sha(rgba) == p['photo']['rgba']
            buf = bytearray(rgba)
            del buf[3::4]
            assert sha(buf) == p['photo']['rgb']
            ppm = scratch / (name + '.ppm')
            ppm.write_bytes(('P6\n%s %s\n255\n' % (p['width'], p['height'])).encode() + buf)
            assert digest(ppm) == p['photo']['ppm']
            env['SHARP_PPM'] = str(ppm)
        path = scratch / (name + '.rgb')
        matrix = run(['bin/dump', 'dump', *args(p)], **env, DUMP=str(path))
        raw = path.read_bytes()
        if p.get('photo'):
            assert sha(raw) == p['photo']['rgb']
        matrices[name] = [json.loads(matrix), len(raw), sha(raw)]
        (root / 'inputs' / (name + '.z')).write_bytes(zlib.compress(raw, 1))
    write(root / 'pixels.json', matrices)
    write(root / 'build.json', dict(commands=build, backend=run(['bin/oracle', 'backend']),
          tools={str(f): digest(f) for f in (cc, sys.executable, lib, c, *runner[:1])},
          python=sys.version, rustc=run([cc, '-Vv']), arch=arch, kernel=list(os.uname()),
          cpu=cpu, cpuinfo=Path('/proc/cpuinfo').read_text(), runner=runner))
    approval = folder / 'standalone.json'
    write(approval, dict(files=inventory(root), modes=['original', 'scalar', 'auto'],
                         order='permutations[trial % 6]', trials=[-2, 11],
                         matrices=['oracle', 'webp'], created=time.time_ns()))
    print('frozen', digest(approval), flush=True)


def args(p):
    return [str(dict({'pattern': 6}, **p)[k]) for k in ('width', 'height', 'input', 'output', 'pattern', 'transfer')]


def capture(folder):
    root = folder / 'history'
    approval = folder / 'standalone.json'
    spec = json.loads(approval.read_text())
    assert inventory(root) == spec['files']
    build = json.loads((root / 'build.json').read_text())
    pin(build['cpu'])
    samples = json.loads((root / 'lock.json').read_text())['historical']['samples']
    with (root / 'refs/summary.csv').open() as f:
        ref = {r['name']: r['fnv64'] for r in csv.DictReader(f)}
    order = list(itertools.permutations(spec['modes']))
    scratch = folder.parent / 'scratch' / build['arch']
    with (folder / 'standalone.jsonl').open('x') as log:
        for matrix in spec['matrices']:
            for p in samples:
                if matrix == 'webp' and not p['extra_WebP']:
                    continue
                name = p['name']
                env = dict(os.environ)
                if p.get('photo'):
                    path = scratch / (name + '.ppm')
                    assert digest(path) == p['photo']['ppm']
                    env['SHARP_PPM'] = str(path)
                def call(mode, trial):
                    cmd = [*build['runner'], 'bin/' + matrix, mode, *args(p)]
                    start = time.monotonic_ns()
                    out = subprocess.run(cmd, cwd=root, env=env, text=True, capture_output=True)
                    log.write(json.dumps([name, trial, cmd, start, time.monotonic_ns(),
                                          out.returncode, out.stdout, out.stderr]) + '\n')
                    log.flush()
                    out.check_returncode()
                    return out.stdout.strip().split(',')
                stats = call('check', None)
                expected = ref[name] if matrix == 'oracle' else None
                for trial in range(-2, 12):
                    for mode in order[trial % 6]:
                        values = call(mode, trial)
                        assert mode == 'original' or values[2:4] == stats
                        expected = expected or values[4]
                        assert expected == values[4], (name, expected, values)
                print(matrix, name, stats, expected, flush=True)
    assert inventory(root) == spec['files']


if __name__ == '__main__':
    folder, parent, photos = map(lambda s: Path(s).resolve(), sys.argv[1:4])
    prepare(folder, parent, photos, sys.argv[4], int(sys.argv[5]))
    capture(folder)

#!/usr/bin/env python3
"""Closed, read-only M3 layer analysis. No codec execution. Run in an empty directory."""
from collections import defaultdict
import csv
import hashlib
import itertools
import json
from pathlib import Path
from statistics import geometric_mean as gm, median
import subprocess
import sys
import zlib

ROOT = Path(__file__).resolve().parents[1]
D = ROOT / 'data'
H = D / 'history'
LOCK = '278f8a3252d676f1c91db8664b48b72892dcc248e6c8666ba469bcd4fe7e0026'
NOISE = '9abec3bf8663d783248687566b366c93f3ec91d953af1f6424b27d0e62072264'
FORMAL = 'f28705375886f5d8096974881335f4d2dce4df6ed1d38f85dbf3aa7e256368a5'
MODES = ('original', 'scalar', 'auto')
ORDERS = list(itertools.permutations(MODES))
NAMES = ('scan1', 'scan2', 'scan3', 'kodim01')
P = ['gallery1', 'gallery5'] + ['kodim%02d' % i for i in range(1, 25)]
TRIALS = [(t, m) for t in range(-2, 12) for m in ORDERS[t % 6]]


def need(ok, message):
    if not ok:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def digest(path):
    return sha(Path(path).read_bytes())


def get(path):
    return json.loads(path.read_bytes())


def table(path):
    with path.open() as f:
        return list(csv.DictReader(f))


def sequence(path):
    return [json.loads(line) for line in path.read_bytes().splitlines()]


def inventory(root):
    return {str(p.relative_to(root)): [p.stat().st_size, digest(p)]
            for p in root.rglob('*') if p.is_file() and not p.is_symlink()}


def check_inventory(root, files):
    actual = inventory(root)
    need(actual.keys() == files.keys(), 'object set mismatch')
    for key in actual:
        need(actual[key] == files[key], 'object mismatch ' + key)


def check_plan(root, plan):
    p = get(plan)
    check_inventory(root, p['files'])
    return p


def validate():
    need(not any(Path.cwd().iterdir()), 'use an empty directory')
    need(len(sys.argv) == 3 and digest(ROOT / 'seal.json') == sys.argv[1] and
         digest(ROOT / 'reader.json') == sys.argv[2], 'untrusted closure')
    reader = check_plan(ROOT / 'reader', ROOT / 'reader.json')
    need(reader['interpreter'] == digest(sys.executable) and reader['python'] == sys.version,
         'reader interpreter drift')
    seal = get(ROOT / 'seal.json')
    manifest = ROOT / 'manifest.json'
    need(digest(manifest) == seal['manifest'] and seal['count'] == len(get(manifest)), 'seal')
    check_inventory(D, get(manifest))
    supplement = ROOT / 'supplement'
    check_plan(supplement, ROOT / 'supplement.json')
    before = get(supplement / 'before.json')
    need(before['seal'] == sys.argv[1] and before['script'] == digest(supplement/'hdr.py')
         and before['created'] > seal['closed'], 'supplement origin')
    need(digest(H / 'lock.json') == LOCK and digest(D / 'native/parent.json') == NOISE
         and digest(D / 'bridge/pre/f3.json') == FORMAL, 'upstream manifest drift')
    check_plan(H, D / 'standalone.json')
    build = get(H / 'build.json')
    need(build['backend'].lower() == 'avx2' and build['cpu'] == 1 and not build['runner'], 'native')
    native = check_plan(D / 'native', D / 'native.json')
    cross = check_plan(D / 'arm/pre', D / 'arm/plan.json')
    need(cross['backend'] == 'Neon' and cross['runner'][1:3] == ['-cpu', 'cortex-a72'], 'NEON')
    for plan in (native, cross):
        need(plan['standalone'] == digest(D / 'standalone.json'), 'fixture approval drift')
    parent = get(D / 'native/parent.json')
    for path, meta in get(D / 'native/build.json')['libs'].items():
        need(meta == parent[path], 'library substitution')
    need(parent['x86_64/libwebp.a'][1] == get(H / 'lock.json')['sdk']['x86_64']['libwebp'],
         'libwebp drift')
    for k, v in native['files'].items():
        if k.endswith('.h'):
            need(parent[k] == v, 'upstream headers')
    for variant in ('direct', 'alloc', 'webp', 'profile'):
        for side in 'AB':
            exe = variant + side
            logs = get(D / 'native/build.json')['commands']
            link, = [cmd for cmd, status, _, _ in logs if cmd[-1] == exe and '-o' in cmd and not status]
            symbols, = [out for cmd, status, out, _ in logs if cmd == [
                '/usr/bin/nm', '--defined-only', exe] and not status]
            need((' __wrap_' in symbols) == (variant in ('alloc', 'profile')), 'wrapped timer')
            libs = ['x86_64/' + side + '/libsharpyuv.a']
            if variant in ('webp', 'profile'):
                libs.insert(0, 'x86_64/libwebp.a')
            maps = (D / 'native' / (exe + '.map')).read_text()
            need(link[1] == variant + '.o' and len([s for s in link if s.endswith('.a')]) == len(libs),
                 'link inputs')
            for key, path in zip(libs, link[2:]):
                need(path.endswith('/' + key) and 'LOAD ' + path + '\n' in maps and path + '(' in maps,
                     'archive member drift')
    return seal['manifest']


def roster():
    # Independently enumerate the historical population from both original reports.
    refs = [table(path / 'summary.csv') for path in (H / 'refs', D / 'arm/pre')]
    samples = get(H / 'lock.json')['historical']['samples']
    fields = ('name', 'width', 'height', 'input', 'output', 'transfer')
    def keys(rows):
        return [tuple(x[k] for k in fields) for x in rows]
    need(len(samples) == 40 and keys(refs[0]) == keys(refs[1]) == keys(samples), 'roster drift')
    need([r['name'] for r in samples if r.get('photo')] == P, 'photo roster')
    need(len({r['name'] for r in samples}) == 40, 'duplicate name')
    for p in samples:
        need(p['extra_WebP'] == (p['output'] == '8' and p['transfer'] == 'srgb'), 'applicability')
        if not p.get('photo'):
            need(p['recipe'] == digest(H / 'tools/oracle.rs'), 'recipe drift')
    return {r['name']: r for r in samples}


def cases(samples):
    return [(m, n) for m in ('oracle', 'webp') for n, p in samples.items()
            if m == 'oracle' or p['extra_WebP']]


def args(p):
    return [p['width'], p['height'], p['input'], p['output'], str(p.get('pattern', 6)), p['transfer']]


def fingerprints(data, width, height, n):
    cmd = [str(ROOT / 'reader/pixels'), str(width), str(height), str(n)]
    return subprocess.check_output(cmd, input=data).decode().split()


def inputs(samples):
    pixels = get(H / 'pixels.json')
    layouts = {}
    need(pixels.keys() == samples.keys(), 'input set')
    for n, p in samples.items():
        data = zlib.decompress((H / 'inputs' / (n + '.z')).read_bytes())
        w, h, size = int(p['width']), int(p['height']), 1 if p['input'] == '8' else 2
        need(pixels[n][1:] == [len(data), sha(data)] and len(data) == w*h*3*size, 'raw input ' + n)
        if n in P:
            need(sha(data) == p['photo']['rgb'] and
                 sha(f'P6\n{w} {h}\n255\n'.encode() + data) == p['photo']['ppm'], 'photo ' + n)
        layouts[n] = fingerprints(data, w, h, size)
    return layouts


def describe(values):
    return dict(count=len(values), low=min(values), median=median(values), high=max(values))


def baseline(path):
    rows = table(path / 'trials.csv')
    summary = table(path / 'summary.csv')
    parts = defaultdict(list)
    for row in rows:
        parts[row['name']].append(row)
    need(list(parts) == [p['name'] for p in summary], 'historic coverage')
    result = {}
    for p in summary:
        name = p['name']
        g = parts[name]
        need([(int(r['trial']), r['mode']) for r in g] == TRIALS, 'historic order')
        need({r['fnv64'] for r in g} == {p['fnv64']}, 'historic digest')
        ns = [median(int(r['ns']) for r in g if r['mode'] == m and int(r['trial']) >= 0) for m in MODES]
        need(f'{ns[0]/ns[2]:.5f}' == p['speedup'], 'historic medians')
        result[name] = ns[0]/ns[2]
    return result


def solo(samples):
    logs = sequence(D / 'standalone.jsonl')
    other = sequence(D / 'arm/runs.jsonl')
    expected = cases(samples)
    need(len(expected) == 75 and len(logs) == 43*75 and len(other) == 75, 'conversion coverage')
    runner = get(D / 'arm/plan.json')['runner']
    old = {r['name']: r for r in table(H / 'refs/summary.csv')}
    arm_old = {r['name']: r for r in table(D / 'arm/pre/summary.csv')}
    report = []
    prev = 0
    for k, (matrix, name) in enumerate(expected):
        p = samples[name]
        chunks = logs[43*k:43*(k+1)]
        times = defaultdict(list)
        peaks = defaultdict(list)
        hashes = set()
        for rec, (trial, mode) in zip(chunks, [(None, 'check'), *TRIALS], strict=True):
            n, t, cmd, start, end, status, out, err = rec
            need(n == name and trial == t and cmd == ['bin/' + matrix, mode, *args(p)]
                 and prev <= start < end and not status and not err, 'trial order ' + name)
            prev = end
            if mode == 'check':
                stats = out.strip().split(',')
                continue
            elapsed, rss, it, passes, signature = out.strip().split(',')
            need([it, passes] == (['0', '0'] if mode == 'original' else stats), 'stats')
            need(0 < int(elapsed) < end-start and int(rss) > 0, 'clock/rss')
            hashes.add(signature)
            if trial >= 0:
                times[mode].append(int(elapsed))
                peaks[mode].append(int(rss))
        need(len(hashes) == 1, 'pixel drift ' + name)
        signature = hashes.pop()
        a, n, cmd, start, end, status, out, err, checksum, length = other[k]
        need((a, n) == (matrix, name) and cmd == [*runner, './' + a, 'check', *args(p)] and
             not status and not err and end > start and out.strip().split(',') == stats, 'ARM check ' + name)
        data = zlib.decompress((D / ('direct' if a == 'oracle' else 'arm') / (name + '.z')).read_bytes())
        w, h, size = int(p['width']), int(p['height']), 1 if p['output'] == '8' else 2
        y = w*h*size
        uv = ((w+1)//2)*((h+1)//2)*size
        arm_bytes = data
        if p['transfer'] != 'srgb':
            supplement = ROOT / 'supplement'
            arm_bytes = zlib.decompress((supplement / (name+'.z')).read_bytes())
            repeated = get(supplement / (name+'.json'))
            need(get(supplement/'before.json')['expected'][name] == checksum and
                 [repeated[j] for j in ('command','status','stdout','stderr','sha256')] ==
                 [cmd,status,out,err,checksum], 'HDR supplemental identity')
        need(len(data) == len(arm_bytes) == length == y+2*uv and sha(arm_bytes) == checksum,
             'plane bytes ' + name)
        need(fingerprints(data, 0, 0, size) == [signature], 'plane FNV ' + name)
        if matrix == 'oracle':
            need(old[name]['fnv64'] == signature, 'historic pixels ' + name)
            arm_sig = signature if data == arm_bytes else fingerprints(arm_bytes, 0, 0, size)[0]
            need(arm_old[name]['fnv64'] == arm_sig, 'historic ARM pixels ' + name)
        row = dict(matrix=p['matrix'] if matrix == 'oracle' else 'WebP', name=name,
                   width=w, height=h, input=p['input'], output=p['output'], transfer=p['transfer'],
                   iterations=int(stats[0]), passes=int(stats[1]), fnv64=signature, sha256=sha(data),
                   arm_sha256=checksum, same_bytes=data == arm_bytes,
                   Y=sha(data[:y]), U=sha(data[y:y+uv]), V=sha(data[y+uv:]), arm_check=True)
        for m in MODES:
            need(len(times[m]) == 12, 'missing trial')
            row[m+'_ns'] = median(times[m])
            row[m+'_min_ns'] = min(times[m])
            row[m+'_max_ns'] = max(times[m])
            row[m+'_kib'] = max(peaks[m])
        row['speedup'] = row['original_ns']/row['auto_ns']
        row['simd'] = row['scalar_ns']/row['auto_ns']
        row['saved_percent'] = 100*(1-row['auto_kib']/row['original_kib'])
        report.append(row)
    return report


def native_order(samples, web):
    if web:
        for n in P:
            for side in 'AB':
                yield n, 3, 'profile', 0, side, 4, side == 'A'
            for i in range(6):
                for side in 'AA':
                    yield n, 3, 'noise', i, side, 2, False
        for block in ('main', 'repeat'):
            for n in P:
                for i in range(6):
                    for side in ('AB', 'BA')[i % 2]:
                        yield n, 3, block, i, side, 2, False
    else:
        for n in samples:
            for layout in range(3):
                for side in 'AB':
                    yield n, layout, 'alloc', 0, side, 2, not layout and side == 'A'
                for i, order in enumerate(('AB', 'BA')):
                    for side in order:
                        yield n, layout, 'direct', i, side, 7, False


def cutoff(path, prefix):
    boundary = get(path / 'noise.json')
    data = (path / 'runs.jsonl').read_bytes()
    need(boundary['bytes'] == len(prefix) and data.startswith(prefix)
         and sha(prefix) == boundary['digest'], 'noise not closed')


def population(samples, logs, web):
    expected = list(native_order(samples, web))
    need(len(logs) == len(expected), 'incomplete native population')
    for record, (name, layout, group, i, side, reps, create) in zip(logs, expected):
        block, pair, n, cmd = record[:4]
        need((block, pair, n, cmd[5], cmd[0][-1]) == (group, i, name, str(layout), side),
             'incorrect native key')


def native(samples, layouts, web):
    root = D / ('webp' if web else 'direct')
    cpu = 3 if web else 2
    pixels = get(H / 'pixels.json')
    path = root / 'runs.jsonl'
    logs = sequence(path)
    population(samples, logs, web)
    if web:
        cutoff(root, b''.join(path.read_bytes().splitlines(keepends=True)[:14*26]))
    packets = defaultdict(list)
    lengths = {}
    for file in root.glob('*.z'):
        buf = zlib.decompress(file.read_bytes())
        if web:
            need(buf[:4] == b'RIFF' and buf[8:16] == b'WEBPVP8 ' and
                 int.from_bytes(buf[4:8], 'little')+8 == len(buf), 'invalid bitstream')
        lengths[file.stem] = [len(buf), sha(buf)]
    need(set(lengths) == (set(P) if web else set(samples)), 'output population')
    prev = 0
    count = 0
    for record, expected in zip(logs, native_order(samples, web), strict=True):
        name, layout, group, i, side, repetitions, create = expected
        block, pair, n, cmd, begin, finish, rc, stdout, stderr = record
        variant = 'webp' if web and group != 'profile' else group
        p = samples[n]
        transfer = dict(srgb='13', pq='16', hlg='18')[p['transfer']]
        need((name, group, i) == (n, block, pair) and not rc and not stderr and prev <= begin < finish,
             'wrong invocation')
        prev = finish
        need(cmd[:8] == ['./'+variant+side, *args(p)[:4], str(layout), str(repetitions), str(int(create))]
             and Path(cmd[8]).name == n+'.rgb' and Path(cmd[9]).name == root.name+'.bin'
             and cmd[10:] == [transfer, str(cpu), *map(str, sum(pixels[n][0], []))], 'client args')
        lines = stdout.splitlines()
        size = 1 if p['input'] == '8' else 2
        step = (4 if layout else 3)*size
        stride = int(p['width'])*step+(23*size if layout == 2 else 0)
        need(lines[0].split(',') == [str(step), str(stride), layouts[n][layout]], 'layout digest')
        need(len(lines) == repetitions+1, 'missing requests')
        prev_end = 0
        for index, line in enumerate(lines[1:]):
            j, lane, ret, start, end, length, rss, calls, part, *alloc = map(int, line.split(','))
            need(j == index and cpu == lane and ret == 1 and prev_end < start < end and rss > 0
                 and length == lengths[n][0] and end-start < finish-begin, 'invalid request')
            prev_end = end
            if block == 'alloc':
                need(calls == len(alloc) > 0 and part == sum(alloc) > 0, 'allocation evidence')
            elif block == 'profile':
                need(calls == 1 and 0 < part < end-start and not alloc, 'conversion evidence')
            else:
                need(not calls and not part and not alloc, 'instrumentation in timing')
            packets[n, layout, block].append((i, side, index, end-start, rss, part))
            count += 1
    need(count == (2080 if web else 3840), 'request total')
    return packets, lengths


def adapter(samples, packets):
    rows = []
    for name in samples:
        for k, layout in enumerate(('RGB', 'ARGB', 'ARGB+23')):
            stats = packets[name, k, 'direct']
            for side in 'AB':
                first = [r[3] for r in stats if r[1] == side and not r[2]]
                warm = [r[3] for r in stats if r[1] == side and r[2] >= 3]
                sizes = [r[5] for r in packets[name, k, 'alloc'] if r[1] == side]
                packed = [r[5] for r in packets[name, 0, 'alloc'] if r[1] == side]
                need(len(first) == len(sizes) == 2 and len(warm) == 8, 'adapter coverage')
                rows.append(dict(name=name, layout=layout, provider=side, first_n=2,
                       first_ns=median(first), first_low=min(first), first_high=max(first),
                       warm_n=8, warm_ns=median(warm), warm_low=min(warm), warm_high=max(warm),
                       peak_kib=max(r[4] for r in stats if r[1] == side),
                       first_alloc_bytes=sizes[0], next_alloc_bytes=sizes[1],
                       extra_first_bytes=sizes[0]-packed[0],
                       extra_next_bytes=sizes[1]-packed[1]))
    return rows


def ratios(pairs):
    need(len(pairs) == 6 and all(a > 0 and b > 0 for a, b in pairs), 'pair count')
    return [b/a for a, b in pairs]


def photos(packets, streams):
    rows = []
    for name in P:
        profile = packets[name, 3, 'profile']
        times = {s: [r for r in profile if r[1] == s and r[2] > 0] for s in 'AB'}
        fa, fb = [median(r[5]/r[3] for r in times[s]) for s in 'AB']
        ca, cb = [median(r[5] for r in times[s]) for s in 'AB']
        noise = [r[3] for r in packets[name, 3, 'noise'] if r[2]]
        spread = max(max(a,b)/min(a,b)-1 for a,b in zip(noise[::2], noise[1::2], strict=True))
        pairs = []
        for block in ('main', 'repeat'):
            data = [r for r in packets[name, 3, block] if r[2]]
            a, b = [[r[3] for r in data if r[1] == s] for s in 'AB']
            changes = ratios(list(zip(a, b, strict=True)))
            pairs.append(dict(block=block, A_ns=median(a), B_ns=median(b),
                low=min(changes), high=max(changes), median=median(changes),
                A_total_ns=sum(a), B_total_ns=sum(b), A_per_s=len(a)*1e9/sum(a),
                B_per_s=len(b)*1e9/sum(b), A_peak_kib=max(r[4] for r in data if r[1]=='A'),
                B_peak_kib=max(r[4] for r in data if r[1]=='B'),
                faster=sum(x < 1/(1+spread) for x in changes)))
        rows.append(dict(name=name, size=streams[name][0], sha256=streams[name][1],
                    A_fraction=fa, B_fraction=fb, A_conversion_ns=ca, B_conversion_ns=cb,
                    conversion_speedup=ca/cb, predicted_ratio=1-fa+fa*cb/ca,
                    aa_max=spread, **{v['block']+'_'+k: x for v in pairs for k,x in v.items()
                                      if k != 'block'}))
    return rows


def bridge_rows(mode, text, proof, timed):
    rows = [json.loads(line) for line in text.splitlines()]
    seq = ([(j, int(i < 2)) for i in range(6) for j in range(3 if mode == 'serial' else 1)]
           + [(3, 1), (3, 0)])
    need(len(rows) == len(seq) == len(proof['records']), 'bridge coverage')
    end = 0
    times = defaultdict(list)
    for i, (r, (sample, warm), ref) in enumerate(zip(rows, seq, proof['records'])):
        need((i, sample, warm, 1, 0, 0, 0, ref['output'][1]) ==
             tuple(r[k] for k in ('i','sample','warm','result','error','cpu','lane','size')),
             'bridge request')
        need(r['fresh'] == (mode == 'serial') and r['step'] == 4, 'invalid source')
        if timed:
            need(end < r['start'] < r['end'], 'bridge timing')
            end = r['end']
            if not warm:
                times[NAMES[sample]].append(end-r['start'])
        else:
            need(not r['start'] and not r['end'], 'bridge check')
    return {n: median(v) for n, v in times.items()}


def guest_profile(path):
    trace = get(path)
    ev = trace['events']
    need(not trace['exit'] and len(ev) == trace['event_count'], 'guest trace')
    tuples = []
    for event in ev:
        if event['fn'] in ('WebPEncode', 'SharpYuvConvert'):
            need(event['cpu_pid'] == trace['pid'] and
                 event['kind'] in ('enter','return'), 'guest event')
            tuples.append(event)
    need(len(tuples) == 80, 'guest count')
    for i in range(0, 80, 4):
        a, b, c, z = tuples[i:i+4]
        need([r['fn'] for r in (a,b,c,z)] == ['WebPEncode', 'SharpYuvConvert',
              'SharpYuvConvert', 'WebPEncode'] and
             [r['kind'] for r in (a,b,c,z)] == ['enter','enter','return','return'] and
             c['result'] == z['result'] == 1 and a['cpu_ns'] < b['cpu_ns'] <
             c['cpu_ns'] < z['cpu_ns'], 'guest pairing')
    return c['cpu_ns']-b['cpu_ns'], z['cpu_ns']-a['cpu_ns']


def bridge():
    root = D / 'bridge'
    lab = root / 'pre'
    plan = check_plan(lab, root / 'plan.json')
    sealed = get(lab / 'f3.json')
    parent = get(D / 'native/parent.json')
    for k, v in plan['files'].items():
        if k.startswith('f3/'):
            need(sealed[k[3:]] == v, 'guest drift')
        elif k not in ('bridge.py', 'f3.json'):
            need(parent[k] == v, 'ELF/input drift')
    data = root / 'runs.jsonl'
    cutoff(root, b''.join(data.read_bytes().splitlines(keepends=True)[:28]))
    logs = sequence(data)
    need(len(logs) == 76, 'bridge schedule')
    points = defaultdict(dict)
    idx = 0
    for block in ('check','noise','main','repeat'):
        for i in range(1 if block == 'check' else 6):
            for pos, side in enumerate('AA' if block == 'noise' else ('AB', 'BA')[i % 2]):
                for mode in ('serial','bgra'):
                    group, pair, cmd, start, end, status, text, err, checksum = logs[idx]
                    idx += 1
                    exe = 'webp' if mode == 'serial' else 'direct'
                    need(group == block and pair == i and start < end and not err and not status and
                         cmd[:-1] == [f'x86_64/{side}/{exe}', mode,
                         'check' if group == 'check' else 'measure',
                         *[f'inputs/{n}.rgba' for n in NAMES]], 'bridge command')
                    ref = get(lab / f'raw/x86_64-S1/{side}-F1-{mode}/receipt.json')
                    need(ref['sha256'] == checksum, 'bridge result identity')
                    if group == 'check':
                        blob = (root / checksum).read_bytes()
                        need(sha(blob) == checksum and len(blob) == ref['bytes'], 'bridge file')
                        cursor = 0
                        for entry in ref['records']:
                            expected, length = entry['output']
                            bitstream = blob[cursor:cursor+length]
                            need(sha(bitstream) == expected, 'bridge output')
                            cursor += length
                        need(cursor == len(blob), 'bridge trailing bytes')
                        if mode == 'serial':
                            need(bitstream == zlib.decompress((D / 'webp/kodim01.z').read_bytes()),
                                 'same photo across clients')
                    slot = (i, pos if group == 'noise' else int(side == 'B'))
                    for name, ns in bridge_rows(mode, text, ref, group != 'check').items():
                        points['native', block, mode, name][slot] = ns
                    if group in ('main', 'repeat'):
                        suffix = 'left' if side == 'A' else 'right'
                        folder = lab / f'f3/{group}/raw/x86_64-S1/p{i:02d}{suffix}-F3-{mode}'
                        timer = get(folder / 'timer.json')
                        need(not timer['exit'] and not timer['changes'] and not timer['before']['probes']
                             and not timer['after']['probes'] and timer['before']['ns'] <= timer['launch']
                             < timer['finish'] <= timer['after']['ns'], 'formal interval')
                        need(get(folder / 'receipt.json')['sha256'] == checksum, 'guest output')
                        output = (folder / 'stdout').read_text()
                        for name, ns in bridge_rows(mode, output, ref, True).items():
                            points['QEMU', block, mode, name][slot] = ns
    rows = []
    for (env, block, mode, name), cells in sorted(points.items()):
        pairs = [(cells[i,0], cells[i,1]) for i in range(6)]
        v = ratios(pairs)
        times = ['']*4
        if env == 'QEMU' and mode == 'serial' and name == 'kodim01':
            times = [t for s in 'AB' for t in guest_profile(
                lab / f'f3/{block}/raw/x86_64-S1/{s}-F1-serial/trace.json')]
        rows.append(dict(environment=env, block=block, mode=mode, sample=name,
                         A_ns=median(a for a,b in pairs), second_ns=median(b for a,b in pairs),
                         paired_delta_pct=100*(median(v)-1), min_ratio=min(v), max_ratio=max(v),
                         profile_A_cpu_ns=times[0], total_A_cpu_ns=times[1],
                         profile_B_cpu_ns=times[2], total_B_cpu_ns=times[3]))
    need(len(rows) == 30, 'bridge cells')
    return rows


def controls(samples):
    rejects = {}
    def reject(key, reason, test):
        try:
            test()
        except ValueError as exc:
            need(str(exc) == reason, 'wrong rejection ' + key)
            rejects[key] = reason
        else:
            raise ValueError('accepted ' + key)
    logs = sequence(D / 'direct/runs.jsonl')
    reject('both providers omit a layout', 'incomplete native population',
           lambda: population(samples, logs[6:], False))
    reject('duplicate hides missing', 'incorrect native key',
           lambda: population(samples, [logs[1]]+logs[1:], False))
    root = D / 'bridge'
    receipt = get(root / 'pre/raw/x86_64-S1/A-F1-serial/receipt.json')
    block = sequence(root / 'runs.jsonl')[4][6]
    original = list(map(json.loads, block.splitlines()))
    for key, field, value, reason in [
            ('reuse converted pixels', 'fresh', 0, 'invalid source'),
            ('failed return', 'result', 0, 'bridge request'),
            ('broken timer', 'end', 0, 'bridge timing'),
            ('changed length', 'size', 1, 'bridge request')]:
        modified = original[:-1]+[dict(original[-1], **{field: value})]
        reject(key, reason, lambda: bridge_rows('serial', '\n'.join(map(json.dumps, modified)),
                                                receipt, True))
    reject('missing pair', 'pair count', lambda: ratios([(12, 8)]*5))
    reject('noise prefix drift', 'noise not closed', lambda: cutoff(root, b''))
    return rejects


def emit(name, rows):
    with Path(name+'.csv').open('x', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator='\n')
        w.writeheader()
        w.writerows(rows)


def main():
    manifest = validate()
    samples = roster()
    negative = controls(samples)
    bridge_data = bridge()
    historical = {}
    for arch, path in [('x86_64', H/'refs'), ('aarch64', D/'arm/pre')]:
        values = baseline(path)
        historical[arch] = gm(values[n] for n in P)
    standalone = solo(samples)
    layouts = inputs(samples)
    direct, _ = native(samples, layouts, False)
    adapter_data = adapter(samples, direct)
    runs, bitstreams = native(samples, layouts, True)
    enc = photos(runs, bitstreams)
    layers = {}
    for matrix in ('original', 'WebP'):
        rows = [r for r in standalone if (r['matrix'] == 'WebP') == (matrix == 'WebP')]
        for group in ('photos', 'srgb', 'hdr', 'thumbnails', 'large-synthetic'):
            def category(r):
                if r['name'] in P:
                    return 'photos'
                if r['transfer'] != 'srgb':
                    return 'hdr'
                return 'thumbnails' if r['width'] <= 160 else 'large-synthetic'
            subset = [r for r in rows if category(r) == group or
                      (group == 'srgb' and r['transfer'] == 'srgb')]
            if subset:
                layers[matrix+'/'+group] = dict(n=len(subset),
                     speedup=gm(r['speedup'] for r in subset), simd=gm(r['simd'] for r in subset),
                     rss_saved=1-gm(r['auto_kib']/r['original_kib'] for r in subset))
    for layout in ('RGB', 'ARGB', 'ARGB+23'):
        data = [r for r in adapter_data if r['layout'] == layout and r['name'] in P]
        for kind in ('first_ns','warm_ns'):
            points = {(r['name'],r['provider']):r[kind] for r in data}
            layers[layout+'/'+kind] = gm(points[n,'A']/points[n,'B'] for n in P)
    web = dict(all_bytes=sum(r['size'] for r in enc),
               fractions={s:describe([r[s+'_fraction'] for r in enc]) for s in 'AB'},
               nested_speedup=gm(r['conversion_speedup'] for r in enc),
               predicted_ratio=gm(r['predicted_ratio'] for r in enc),
               noise=describe([r['aa_max'] for r in enc]))
    for block in ('main','repeat'):
        changes = [r[block+'_median'] for r in enc]
        web[block] = dict(speedup=1/gm(changes), saved=1-gm(changes), ratios=describe(changes),
                          faster=sum(x < 1 for x in changes),
                          outside_aa=sum(r[block+'_faster'] >= 5 for r in enc))
    web['both_outside_aa'] = sum(min(r['main_faster'], r['repeat_faster']) >= 5 for r in enc)
    result = dict(manifest=manifest, reader=sys.argv[2], historical=historical, layers=layers,
                  encode=web, controls=negative, formal_status='unchanged', grade='descriptive only',
                  coverage=dict(standalone_checks=75, standalone_timed=2700, standalone_warmups=450,
                      cross_checks=75, adapter_cells=len(adapter_data), adapter_requests=3840,
                      webp_requests=2080, native_bridge_processes=76, comparison_rows=len(bridge_data)))
    emit('standalone', standalone)
    emit('adapter', adapter_data)
    emit('encoding', enc)
    emit('bridge', bridge_data)
    Path('results.json').write_text(json.dumps(result, sort_keys=True, indent=2)+'\n')
    print('verified', manifest, digest('results.json'))


if __name__ == '__main__':
    main()

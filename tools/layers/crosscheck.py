#!/usr/bin/env python3
"""Independent counter for native headline numbers. No imports from the runner or reader."""
import csv
import hashlib
import json
import math
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median
import sys

root = Path(sys.argv[1]).resolve() / 'data'
if any(Path.cwd().iterdir()):
    raise ValueError('empty directory required')


def check(cond):
    if not cond:
        raise ValueError('independent count mismatch')


def geometric(values):
    vals = list(values)
    return math.exp(math.fsum(map(math.log, vals))/len(vals))


def load(path):
    return [json.loads(x) for x in (root / path).read_text().splitlines()]


# Take the original reports as an independent roster, ignoring the capture schedule.
refs = list(csv.DictReader((root/'arm/pre/summary.csv').read_text().splitlines()))
pictures = {'gallery1', 'gallery5'} | {f'kodim{k:02}' for k in range(1,25)}
names = {r['name'] for r in refs}
web = {r['name'] for r in refs if (r['output'], r['transfer']) == ('8','srgb')}
check(len(names) == 40 and len(web) == 35 and pictures <= web)
cases = {('oracle', n) for n in names} | {('webp', n) for n in web}
solo = defaultdict(dict)
for n, trial, cmd, _, _, rc, values, err in load('standalone.jsonl'):
    key = (cmd[0][4:], n, cmd[1])
    check(rc == 0 and not err and trial not in solo[key])
    solo[key][trial] = values.split(',')[0]
check(set(solo) == {(m, n, v) for m,n in cases for v in ('check','auto','original','scalar')})
for (_, _, v), rows in solo.items():
    check(set(rows) == ({None} if v == 'check' else set(range(-2, 12))))
arm = load('arm/runs.jsonl')
check(len(arm) == 75 and {(m,n) for m,n,*_ in arm} == cases)
counts = Counter()
for block, pair, n, cmd, _, _, status, values, err in load('direct/runs.jsonl'):
    check(not status and not err)
    counts[block,n,int(cmd[5]),cmd[0][-1]] += len(values.splitlines())-1
check(counts == Counter({(block,n,i,side): size for block,size in [('alloc',2),('direct',14)]
                         for n in names for i in range(3) for side in 'AB'}))
wall = {}
profiles = defaultdict(list)
for stage, pair, name, cmd, _, _, status, values, err in load('webp/runs.jsonl'):
    check(not status and not err)
    side = cmd[0][-1]
    for line in values.splitlines()[2:]:
        index, _, success, start, stop, _, _, calls, elapsed = map(int, line.split(','))
        check(success == 1 and stop > start and index > 0)
        if stage == 'profile':
            check(calls == 1)
            profiles[name,side].append(elapsed)
        elif stage in ('main', 'repeat'):
            key = (stage, name, side, pair)
            check(key not in wall and calls == elapsed == 0)
            wall[key] = stop-start
check(len(wall) == 26*24 and len(profiles) == 52)
primary = {}
for stage, pair, cmd, _, _, rc, text, err, checksum in load('bridge/runs.jsonl'):
    if stage in ('main', 'repeat') and cmd[1] == 'serial':
        raw = (root / 'bridge' / checksum).read_bytes()
        check(not rc and not err and hashlib.sha256(raw).hexdigest() == checksum)
        row, = [x for x in map(json.loads, text.splitlines()) if x['sample'] == 3 and not x['warm']]
        key = stage, pair, cmd[0].split('/')[1]
        check(key not in primary)
        primary[key] = row['end']-row['start']
check(len(primary) == 24)


def independent(m, n, v):
    return median(int(solo[m,n,v][i]) for i in range(12))


report = {m: geometric(independent(m,n,'original')/independent(m,n,'auto') for n in pictures)
          for m in ('oracle', 'webp')}
report['profile'] = geometric(median(profiles[n,'A'])/median(profiles[n,'B']) for n in pictures)
for block in ('main', 'repeat'):
    # Even sample counts require inverting the median B/A, not averaging inverse ratios.
    report[block+'_paired'] = 1/geometric(median(wall[block,n,'B',i]/wall[block,n,'A',i]
                                          for i in range(6)) for n in pictures)
    report[block+'_ELF'] = 100*(median(primary[block,i,'B']/primary[block,i,'A']
                                      for i in range(6))-1)
Path('audit.json').write_text(json.dumps(report, sort_keys=True, indent=2)+'\n')

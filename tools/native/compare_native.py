#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Only read the first report after both sealed replay passes have finished."""
import csv
import hashlib
import json
from pathlib import Path
import sys


def digest(f):
    return hashlib.sha256(f.read_bytes()).hexdigest()


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def compare(first, second, independent):
    tables = ('verdicts', 'cells', 'pairs', 'timing', 'bindings', 'profile', 'functions')
    files = {'report.json', *(t+'.csv' for t in tables)}
    hashes = []
    for folder in first, second:
        require({p.name for p in folder.iterdir()} == files, 'report inventory')
        hashes.append({name: digest(folder / name) for name in sorted(files)})
    require(hashes[0] == hashes[1], 'replay differs from publication')
    raw = independent / 'independent.json'
    computed = json.loads(raw.read_bytes())
    require(set(computed) == {'D1', 'D2', 'S1'}, 'independent grades')
    counts = {k: len(v) for k, v in computed.items()}
    require(counts == dict(D1=70, D2=70, S1=41), 'independent coverage')
    with (second / 'verdicts.csv').open() as f:
        for row in csv.DictReader(f):
            got = computed[row['grade']].pop(row['key'])
            expected = [int(row['threshold_ppm']), float(row['main_pct']),
                        float(row['repeat_pct']), row['verdict']]
            require(got == expected, (row, got))
    require(not any(computed.values()), 'missing metric')
    report = json.loads((second / 'report.json').read_bytes())
    seal = report['seal']
    run = 'M3-native-' + seal['manifest'][:12] + '-' + hashes[0]['report.json'][:12]
    return dict(run=run, architecture=report['architecture'], manifest=seal['manifest'],
                lock=seal['lock'], approval=seal['approval'], first=hashes[0], replay=hashes[1],
                independent=digest(raw), checked=counts, differences=[])


if __name__ == '__main__':
    print(json.dumps(compare(*map(Path, sys.argv[1:])), sort_keys=True, indent=2))

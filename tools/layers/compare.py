#!/usr/bin/env python3
"""Compare only after two complete offline runs and the separate recount."""
import csv
import hashlib
import json
import math
from pathlib import Path
import sys

first, second, audit = map(Path, sys.argv[1:4])


def hashes(path):
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(path.glob('*'))}


a, b = hashes(first), hashes(second)
if a != b or set(a) != {'results.json','adapter.csv','bridge.csv','encoding.csv','standalone.csv'}:
    raise ValueError('report mismatch')
r = json.loads((second/'results.json').read_bytes())
scores = json.loads((audit/'audit.json').read_bytes())
targets = {'oracle':r['layers']['original/photos']['speedup'],
           'webp':r['layers']['WebP/photos']['speedup'], 'profile':r['encode']['nested_speedup']}
for phase in ('main','repeat'):
    targets[phase+'_paired'] = r['encode'][phase]['speedup']
    with (second/'bridge.csv').open() as f:
        row, = [x for x in csv.DictReader(f) if (x['environment'], x['block'], x['mode'], x['sample'])
                == ('native', phase, 'serial', 'kodim01')]
        targets[phase+'_ELF'] = float(row['paired_delta_pct'])
if scores.keys() != targets.keys() or any(not math.isclose(scores[k], v, rel_tol=1e-12, abs_tol=1e-12)
                                          for k,v in targets.items()):
    raise ValueError('independent calculation mismatch')
print(json.dumps(dict(run='M3-layers-'+r['manifest'][:12]+'-'+a['results.json'][:12],
      manifest=r['manifest'], reader=r['reader'], first=a, replay=b, differences=[],
      audit=scores, audit_differences=[], audit_files=hashes(audit)), indent=2, sort_keys=True))

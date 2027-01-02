# SPDX-License-Identifier: BSD-3-Clause
"""Scope and expected public call sites, locked independently of C output."""
import hashlib
import itertools
import json
from pathlib import Path

from probes import CONVERT, OPTIONS

MACHINES = {'x86_64': ('Haswell-noTSX', 'has3'), 'aarch64': ('cortex-a72', 'arm3')}
ROOTS = {'D1': '/installed', 'D2': '/target', 'S1': '/static'}
LIB = 'libsharpyuv.so.0.1.2'
ARCHIVE = 'libsharpyuv.a'
CLIENTS = ('assertions', 'ndebug')
F0 = ('one', 'zero', 'one', 'hundred', 'error', 'cold', 'policy', 'concurrent')
ENV = ['COLUMNS=80', 'LC_ALL=C', 'LINES=24', 'PATH=/usr/bin:/bin', 'SHELL=/bin/sh']
DW = (35, 13)
INPUT_SIZE = 2*13*(4*35+6)


def need(ok, reason):
    if not ok:
        raise ValueError(reason)


def digest(path):
    with Path(path).open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def read(path):
    return json.loads(Path(path).read_bytes())


def write(path, value):
    with Path(path).open('x') as f:
        json.dump(value, f, indent=2, sort_keys=True)
        f.write('\n')


def roster():
    dims = itertools.product([8, 10, 12, 16], [8, 10, 12], range(6),
                             [1, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18])
    return [[i, ib, ob, layout, tf, CONVERT if tf == 13 else OPTIONS]
            for i, (ib, ob, layout, tf) in enumerate(dims, 1)]


def schedule(grade, b):
    jobs = []
    cwd = b['cwd']
    def add(phase, who, mode, residue=False):
        key = f'{len(jobs):03}-{stage}-{phase}-{who}-{mode}'
        folder = cwd+'/runs/'+key
        binding = b[provider if grade=='S1' else 'shared'][who]
        argv = [binding['path']]
        if who == 'client':
            argv += [mode, folder+'/start', folder+'/planes']
        else:
            argv += [folder+'/'+f for f in ('events', 'arguments', 'inputs', 'start')]
            if mode != 'grid':
                argv += ['--'+mode]
        jobs.append(dict(id=key, stage=stage, provider=provider, phase=phase, mode=mode,
                         who=who, residue=residue, argv=argv, exe=binding['sha256']))
    for stage in (('A','B') if grade=='S1' else ('A','B','rollback')):
        provider = 'B' if stage=='B' else 'A'
        if stage!='rollback':
            for mode in F0:
                add('F0','client',mode)
        for who in CLIENTS:
            add('F0',who,'known',True)
            if stage!='rollback':
                add('negative',who,'skip')
                add('negative',who,'reject')
        if stage=='A':
            stage='baseline'
            for who in CLIENTS:
                add('F2',who,'grid')
            stage='A'
        for phase in ('F1','F2'):
            for who in CLIENTS:
                add(phase,who,'grid')
    return jobs

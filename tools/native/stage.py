#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Make a transportable native-only input directory, or verify it before use."""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tarfile

from prepare_native import (GRADES, LOCK, compile_caller, files, material, need,
                            put, read, sha)


def check(pre, arch):
    need(sha(pre/'lock.json') == LOCK, 'sample lock')
    roster = read(pre/'lock.json')
    candidate = roster['sdk'][arch]
    d = pre/arch
    build = read(d/'build.json')
    need(sha(d/'sdk.tar.gz') == candidate['sdk'], 'P1 archive')
    with tarfile.open(d/'sdk.tar.gz') as package:
        for name in ('libsharpyuv.so.0.1.2', 'libsharpyuv.a'):
            data = package.extractfile('sdk/lib/'+name).read()
            need(hashlib.sha256(data).hexdigest() == sha(d/'B'/name), 'P1 member')
    for file, key in [('libwebp.a','libwebp'), ('libwebp.so.7.2.0','shared'), ('cwebp','cwebp')]:
        need(sha(d/file) == candidate[key], 'original '+file)
    decoder = 'lib/libwebpdecoder.so.3.2.0'
    expected = read(pre/'scan/parents'/arch/'d1.json')['dynamic'][decoder]
    need(sha(pre/'install'/decoder) == expected[1], 'native decoder')
    for name in ['webp','direct','cwebp','enter','F0-static','B/libsharpyuv.so.0.1.2',
                 'A/libsharpyuv.so.0.1.2','../install/'+decoder]:
        hdr = (d/name).read_bytes()[:20]
        need(hdr[:6] == b'\x7fELF\x02\x01' and
             struct.unpack_from('<H',hdr,18)[0] == {'aarch64':183,'x86_64':62}[arch], name)
    for g in GRADES:
        legacy = read(pre/'expected'/(arch+'-'+g+'.json'))
        for m in ['serial']+(['scan3'] if g!='S1' else []):
            need({(j['stage'],j['phase']) for j in legacy if j['stage'] in ('A','B') and j['mode']==m}
                 == {(p,f) for p in 'AB' for f in ('F1','F2')}, 'scan3 controls')
    names = [p['name'] for p in roster['historical']['samples'] if p.get('photo')]
    need(names == ['gallery1','gallery5']+['kodim%02d'%n for n in range(1,25)], 'roster')
    for p in roster['historical']['samples']:
        if 'photo' in p:
            for ext in ['png','rgba']:
                need(sha(pre/'inputs'/(p['name']+'.'+ext)) == p['photo'][ext], p['name'])
    prefix = pre/'runtime'/build['cwd'][1:]
    need(sha(prefix/'dynamic/bin/cwebp') == candidate['cwebp'], 'D2 original binary')
    print(arch, 'inputs only', candidate['sdk'], '26 photos', flush=True)


def links(pre):
    return {str(p.relative_to(pre)):os.readlink(p) for p in pre.rglob('*') if p.is_symlink()}


def start(seed, run):
    expected = read(seed/'inputs.json')
    arch = expected['architecture']
    pre = seed/'pre'
    need(expected['inputs']==files(pre) and expected['links']==links(pre), 'seed drift')
    check(pre,arch)
    if run is None:
        return
    need(os.uname().sysname=='Linux' and os.uname().machine==arch, 'native Linux '+arch+' required')
    need(('asimd' if arch=='aarch64' else 'avx2') in Path('/proc/cpuinfo').read_text(),
         'processor feature unavailable')
    need({0,1} <= os.sched_getaffinity(0), 'legacy CPU affinity')
    need('16.3' in subprocess.check_output(['gdb','--version'],text=True).splitlines()[0], 'GDB 16.3')
    need(not run.exists() and not any(c.isspace() for c in str(run)), 'new work directory without spaces')
    shutil.copytree(pre,run/'pre',symlinks=True)
    compile_caller(run/'pre',arch)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    sub=parser.add_subparsers(dest='action',required=True)
    new=sub.add_parser('stage')
    new.add_argument('arch',choices=['aarch64','x86_64'])
    for name in ('noise','ab','workspace','seed'):
        new.add_argument(name,type=Path)
    for name in ('verify','start'):
        mode=sub.add_parser(name)
        mode.add_argument('seed',type=Path)
        if name=='start':
            mode.add_argument('run',type=Path)
    args=parser.parse_args()
    if args.action=='stage':
        pre=args.seed/'pre'
        material(pre,args.noise,args.ab,args.workspace,args.arch,stage_only=True)
        check(pre,args.arch)
        put(args.seed/'inputs.json',dict(architecture=args.arch,inputs=files(pre),links=links(pre)))
    else:
        start(args.seed.resolve(),args.run.resolve() if args.action=='start' else None)

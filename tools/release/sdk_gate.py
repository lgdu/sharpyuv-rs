#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Promote immutable SDK bytes. Pins belong to the receiver, outside the SDK."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import tarfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'd1'))
import package

PINS = {
    'x86_64': ('dad4a59ff9e14971a3ceaa267551c4db',
               'bbee5d89b23d0abc73652d164b9091b6a94a44d98cd5dfb49d7d2160fb1bd8d2',
               'a41d5d166355852b5e7d510b1c3b558e86fdab40f63cc1f3c27a9325c6e77619'),
    'aarch64': ('711cd2e0d4504e1f99789191e0dcec46',
                '6a0f644d195e4f77a778faa86397b4e1b5f0e62525ea9811562037c369d590e6',
                'dd5b3b36b94f7b56962767f9a126bb12e32346a26c3ff3c6c41fcf00943e87aa')
}
SO = 'libsharpyuv.so.0.1.2'
AR = 'libsharpyuv.a'
P0 = '9bfbc46972007eeed8fdd0363b373130293b234841695ffc855f8ace344e9e00'
P1 = '6c0c772a8ab6b602efab9b3522b4bb1024e72ac8009f1188f70af04e6981e70a'
SHA = 'b82f5d9eea7ad890ccd35ffb2dbdff5929f3eb34'


def require(test, message):
    if not test:
        raise ValueError(message)


def digest(p):
    with Path(p).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def read(p):
    return json.loads(Path(p).read_bytes())


def write(p, obj):
    p.parent.mkdir(exist_ok=True, parents=True)
    with p.open('x') as out:
        print(json.dumps(obj, sort_keys=True, separators=(',', ':')), file=out)


def files(root):
    return {str(p.relative_to(root)): (['link', os.readlink(p)] if p.is_symlink()
            else [p.stat().st_size, digest(p)]) for p in sorted(root.rglob('*'))
            if p.is_symlink() or p.is_file()}


def verify(d, arch):
    build, sdk, record = PINS[arch]
    require(digest(d/'build.json') == record, 'external record')
    b = package.verify_build(d)
    require((b['build_id'], b['commit'], b['target']) ==
            (build, SHA, arch+'-unknown-linux-gnu') and not b['baseline'], 'build target')
    require(digest(d/'sdk.tar.gz') == sdk, 'SDK digest')
    package.check_flags((d/'raw/cargo.log').read_text(), b['target'])
    return b


def receive(src, arch, dest):
    b = verify(src, arch)
    dest.mkdir(parents=True)
    for key in ['build.json','package.json','sdk.tar.gz']:
        shutil.copyfile(src/key, dest/key)
    shutil.copytree(src/'raw',dest/'raw')
    verify(dest, arch)
    with tarfile.open(dest/'sdk.tar.gz') as archive:
        archive.extractall(dest, filter='data')
    package.verify(dest)
    sdk = dest/'sdk'
    require((sdk/'COMMIT').read_text().strip() == SHA, 'commit')
    require((sdk/'SOURCE_TREE').read_text().strip() == b['tree'], 'tree')
    return files(sdk)


def promote(src, dest):
    require(digest(src/'manifest.json') == P1, 'P1 authority')
    manifest = read(src/'manifest.json')
    for arch, (build, sdk, record) in PINS.items():
        base = src/arch/'P1/candidate'
        d = dest/arch
        installed = receive(base, arch, d)
        for name, data in files(d).items():
            if data[0] == "link":
                data = [(d/name).stat().st_size, digest(d/name)]
            require(manifest[str((base/name).relative_to(src))] == data, name)
        write(d/'selection.json', dict(build=build, sdk=sdk, record=record, commit=SHA,
              target=arch, authority=P1, contents=installed, default_switch=False))
        shutil.rmtree(d/'sdk')
        with (d/'SHA256SUMS').open('x') as out:
            for k, (_, sha) in files(d).items():
                if k != 'SHA256SUMS':
                    print(sha+'  '+k, file=out)
        print(arch, build, sdk)


if __name__ == '__main__':
    if sys.argv[1] == 'promote':
        promote(*map(Path,sys.argv[2:]))
    elif sys.argv[1] == 'receive':
        where, arch, dest = sys.argv[2:]
        got = receive(Path(where), arch, Path(dest))
        require(got == read(Path(where)/'selection.json')['contents'], 'payload')
    else:
        raise SystemExit('promote SOURCE OUT or receive RELEASE ARCH EMPTY')

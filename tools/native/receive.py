#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Restore a private benchmark artifact. Never execute code from the ZIP."""
import argparse
import base64
import csv
import hashlib
import io
import json
from pathlib import Path
import tarfile
import zipfile


def check(value, why):
    if not value:
        raise ValueError(why)


def digest(f):
    with f.open('rb') as inp:
        return hashlib.file_digest(inp, 'sha256').hexdigest()


def decode(csv_file, tar_file):
    reader = csv.reader(csv_file)
    check(next(reader) == ['chunk', 'sha256', 'base64'], 'chunk header')
    previous = 49152
    for i, (seq, sha, text) in enumerate(reader):
        check(previous == 49152 and str(i) == seq, 'chunk sequence')
        data = base64.b64decode(text, validate=True)
        check(0 < len(data) <= 49152 and hashlib.sha256(data).hexdigest() == sha,
              'chunk digest')
        tar_file.write(data)
        previous = len(data)
    check(tar_file.tell() > 0, 'empty evidence')


def receive(archive, metadata, jobs, target, runner_id, runner_name):
    artifacts = json.loads(metadata.read_bytes())['artifacts']
    artifact, = [x for x in artifacts if x['name'] == 'sharp-aarch64']
    job, = json.loads(jobs.read_bytes())['jobs']
    check(job['runner_id'] == runner_id and job['runner_name'] == runner_name
          and job['conclusion'] == 'success' and job['name'] == 'native'
          and job['workflow_name'] == 'SharpYUV ARM64 validation'
          and job['run_id'] == artifact['workflow_run']['id'], 'runner or run mismatch')
    check(archive.stat().st_size == artifact['size_in_bytes']
          and 'sha256:'+digest(archive) == artifact['digest'], 'workflow ZIP digest')
    with zipfile.ZipFile(archive) as z:
        check(z.namelist().count('native-evidence.csv') == 1, 'evidence transport count')
        with z.open('native-evidence.csv') as raw, target.open('xb') as out:
            decode(io.TextIOWrapper(raw,encoding='ascii',newline=''), out)
    with tarfile.open(target) as t:
        members = t.getmembers()
        check(len(members) == len({m.name for m in members}), 'duplicate output')
        check(all(m.name.split('/')[0] == 'delivery' and '..' not in m.name.split('/')
                  and (m.isfile() or m.isdir()) for m in members), 'invalid delivery')
        read = lambda name: t.extractfile('delivery/'+name).read()
        receipt = json.loads(read('receipt.json'))
        check(receipt['architecture'] == 'aarch64' and receipt['differences'] == []
              and receipt['first'] == receipt['replay']
              and receipt['checked'] == dict(D1=70,D2=70,S1=41), 'replay receipt')
        for name, sha in receipt['first'].items():
            check(hashlib.sha256(read('first/'+name)).hexdigest() == sha, name)
        expected = read('evidence.tar.zst.sha256').decode().split()
        check(expected == [hashlib.file_digest(t.extractfile('delivery/evidence.tar.zst'),
                                              'sha256').hexdigest(), 'evidence.tar.zst'],
              'evidence payload')
    print(json.dumps(dict(run=job['run_id'], job=job['id'], runner=job['runner_name'],
                          artifact=artifact['id'], zip_digest=artifact['digest'],
                          delivery=digest(target), replay=receipt['run']), indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    for name in ('archive', 'metadata', 'jobs', 'target'):
        parser.add_argument(name, type=Path)
    parser.add_argument('--runner-id',type=int,required=True)
    parser.add_argument('--runner-name',required=True)
    receive(**vars(parser.parse_args()))

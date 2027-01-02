# SPDX-License-Identifier: BSD-3-Clause
"""Fixed three-request tests. Only the external observer knows the injected scenario."""
import hashlib
import json
from pathlib import Path

ARCH = {'x86_64':'has3','aarch64':'arm3'}
ROOTS = {'D1':'/installed','D2':'/target','S1':'/static'}
ENTRIES = ('convert','options','explicit','encode')
F0 = ('one','zero','one','hundred','error','cold','policy','concurrent')
WEB = 'libwebp.so.7.2.0'
SHARP = 'libsharpyuv.so.0.1.2'
WEB_API = ['WebPEncode','WebPPictureSharpARGBToYUVA','WebPPictureImportRGBA','WebPPictureAllocYUVA',
           'WebPEncodingSetError','WebPPictureARGBToYUVADithered','WebPPictureARGBToYUVA','WebPMemoryWrite']


def need(ok, reason):
    if not ok:
        raise ValueError(reason)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def digest(f):
    with Path(f).open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def read(f):
    return json.loads(Path(f).read_bytes())


def write(f,obj):
    with Path(f).open('x') as stream:
        json.dump(obj,stream,indent=2,sort_keys=True)
        stream.write('\n')


def schedule(b,grade):
    jobs = []
    cwd = b['cwd']

    def add(phase,entry,mode):
        who = ('client' if phase=='F0' else 'direct' if entry in ENTRIES[:2] else 'webp')
        app = b[p if grade=='S1' else 'shared'][who]
        uid = f'{len(jobs):03}-{stage}-{phase}-{entry}-{mode}'
        out = cwd+'/out/'+uid
        if phase=='F0':
            args = [mode,cwd+'/upstream/4x2.rgba',out+'/planes']
        else:
            args = [entry,'invalid' if mode=='invalid' else 'valid',cwd+'/inputs/trio.rgba',out]
        jobs.append(dict(id=uid,provider=p,stage=stage,phase=phase,entry=entry,mode=mode,
                         who=who,exe=app['sha256'],argv=[app['path'],*args]))
    for stage in (('A','B') if grade=='S1' else ('A','B','rollback')):
        p = 'B' if stage=='B' else 'A'
        for mode in F0 if stage!='rollback' else ('one',):
            add('F0','cal',mode)
        for phase in ('F1','FI','F2'):
            for entry in ENTRIES:
                if phase=='FI':
                    add(phase,entry,'allocation')
                    if entry in ENTRIES[2:]:
                        add(phase,entry,'external')
                else:
                    add(phase,entry,'normal')
                    if entry in ENTRIES[:2]:
                        add(phase,entry,'invalid')
    return jobs


def bindings(b,grade,j):
    static = grade=='S1'
    who,p = j['who'],j['provider']
    obj = b[p][who if static else 'sharp']
    syms = list(obj['symbols'])
    if not static and who=='webp':
        syms += b['shared'][WEB]['symbols']
    aux = [] if who=='client' else [b['malloc'],*obj.get('rust',[])]
    return syms,aux

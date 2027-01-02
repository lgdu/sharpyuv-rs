# SPDX-License-Identifier: BSD-3-Clause
"""Bind M3 test inputs to the separate signed-off §5 manifest. Never re-label an M1 build."""
import hashlib
import json
import tarfile

MANIFEST = '6c0c772a8ab6b602efab9b3522b4bb1024e72ac8009f1188f70af04e6981e70a'
LIBS = {'libsharpyuv.so.0.1.2':'libsharpyuv_c.so','libsharpyuv.a':'libsharpyuv_c.a'}


def require(ok,key):
    if not ok:
        raise ValueError('P1 provenance '+key)


def sha(f):
    with f.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def approval(d):
    f=d.parent/'p1-manifest.json'
    require(sha(f)==MANIFEST,'§5 manifest')
    return json.loads(f.read_bytes())


def verify(d,selection,build):
    index=approval(d)
    prefix=d.name+'/P1/candidate/'
    sdk=d/'sdk.tar.gz'
    grid=(d/'parents').is_dir()
    external=(d/'parents' if grid else d)/('d1-candidate-build.json' if grid else 'parent-d1-candidate-build.json')
    require(index[prefix+'build.json'][1]==sha(external) and json.loads(external.read_bytes())==build,'build')
    require(index[prefix+'sdk.tar.gz'][1]==sha(sdk)==selection['archive']
            and selection['authority']==MANIFEST and selection['build_id']==build['build_id']
            and build['target']==d.name+'-unknown-linux-gnu','archive')
    if not grid:
        require(index[prefix+'package.json'][1]==sha(d/'parent-d1-candidate-package.json'),'package')
    with tarfile.open(sdk) as bundle:
        for name,raw in LIBS.items():
            f=d/'B'/name
            member='sdk/lib/'+name
            require(index[prefix+member]==index[prefix+'raw/'+raw]==[f.stat().st_size,sha(f)]
                    and sha(f)==build['raw'][raw]==build['artifacts'][raw]['sha256']
                    ==hashlib.file_digest(bundle.extractfile(member),'sha256').hexdigest(),name)
    return selection['archive']


def calibrator(d,p,selected):
    index=approval(d)
    folder=d/p
    for name in ('client','link.map','client-inputs.json','client-link.json','client-link.stdout'):
        require(index['smoke/'+d.name+'/'+p+'/'+name][1]==sha(folder/name),name)
    meta=json.loads((folder/'binding.json').read_bytes())
    inputs=json.loads((folder/'client-inputs.json').read_bytes())
    require(inputs==meta['inputs'] and inputs['libsharpyuv.a']==sha(folder/'libsharpyuv.a')
            and inputs['client.o']==index['smoke/'+d.name+'/client.o'][1]
            and meta['selected']==selected((folder/'link.map').read_text(),(folder/'client-link.stdout').read_text())
            and meta['map']==sha(folder/'link.map') and meta['exe']['sha256']==sha(folder/'client'),'calibrator')

# SPDX-License-Identifier: BSD-3-Clause
"""Supplementary file-level tests on disposable copies after a successful canonical replay."""
from pathlib import Path
import ctypes
import json
import shutil
import sys


def exercise(e,out):
    out.mkdir()
    sys.path[:0]=[str(e/'tools'/name) for name in ('fault','matrix','d1','static')]
    import check
    import controls
    import provenance
    import seal
    from spec import need,read,write,ARCH,ROOTS

    decoder=ctypes.CDLL(str(e/'decoder.so'))
    src=(e/'trio.rgba').read_bytes()
    results={}
    key='tools/fault/check.py'
    substitute=out/'substitute'/key
    substitute.parent.mkdir(parents=True)
    shutil.copyfile(e/'tools/matrix/planes.py',substitute)
    results['substitute']=controls.reject(seal.matches,'changed '+key,{key:read(e/'freeze.json')['files'][key]},
                                          seal.snapshot(out/'substitute'))

    for arch in ARCH:
        b,_=provenance.verify(e,arch)
        for grade in ROOTS:
            label=arch+'-'+grade
            vm=e/'raw'/label
            data=vm/'results'
            installed=provenance.tree(e,arch,grade,b,'B',read(data/'B.json'))
            j,=[j for j in read(vm/'plan.json')['jobs'] if j['stage']=='B' and j['mode']=='allocation'
                and j['entry']=='encode']
            f=data/j['id']
            t=read(f/'trace.json')
            args=[j,t,*provenance.process(e/arch,grade,b,j,t,installed),src,decoder]
            rows,chunks=check.inspect(f,*args)
            need([r['result'] for r in rows]==[1,0,1] and chunks[0]!=chunks[2],'test precondition')
            tests=results[label]={}
            for name,content in [('empty',b''),('stale',chunks[0][0])]:
                copy=out/label/name
                shutil.copytree(f,copy)
                path=copy/'files/2.bin'
                with path.open('xb') as stream:
                    stream.write(content)
                tests[name]=controls.reject(check.inspect,'stale or empty failure output',copy,*args)
            copy=out/label/'code'
            copy.mkdir()
            for name in ('stderr','trace.json'):
                shutil.copyfile(f/name,copy/name)
            shutil.copytree(f/'files',copy/'files')
            caller=[json.loads(line) for line in (f/'stdout').read_bytes().splitlines()]
            need(caller[3]['id']==2 and caller[3]['error']==1,'original OOM')
            caller[3]['error']=0
            with (copy/'stdout').open('x') as stream:
                for obj in caller:
                    print(json.dumps(obj),file=stream)
            tests['code']=controls.reject(check.inspect,'picture error code',copy,*args)
            # Alter only the middle request’s observed Rust return value.
            denied,=[v for v in t['allocations'] if v['request']==2]
            returned,=[v for v in denied['events'] if v['kind']=='return' and v['fn']=='buffer0']
            need(returned['vector']==[1<<63],'original failed buffer')
            returned['vector']=[75,1,75]
            write(out/label/'wrong-vector.json',t)
            tests['vector']=controls.reject(check.inspect,'Rust scratch result',f,*args)
    write(out/'tests.json',results)
    print('Verified extra controls on separate file copies for all six targets.')


if __name__=='__main__':
    exercise(Path(sys.argv[1]).resolve(),Path(sys.argv[2]).resolve())

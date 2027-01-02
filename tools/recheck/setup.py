# SPDX-License-Identifier: BSD-3-Clause
"""New acceptance inputs. No SDK rebuild, no changes to any parent manifest."""
import hashlib, json, os, shutil, subprocess, sys, tarfile, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOLS = HERE.parent
W = Path('/workspace')
P = W/'m3/e'
ARCH = ('x86_64','aarch64')
LIB = 'libsharpyuv.so.0.1.2'
AR = 'libsharpyuv.a'
SDK = dict(x86_64='bbee5d89b23d0abc73652d164b9091b6a94a44d98cd5dfb49d7d2160fb1bd8d2',
           aarch64='6a0f644d195e4f77a778faa86397b4e1b5f0e62525ea9811562037c369d590e6')
PINS = dict(matrix='bc210ff1bf8503156e267fdde6632bb833fabe8cdb3a4f8393443cbe1c5bea95',
            grid='be68ad37246937d1cbafcf77679aa377911c145ee53e82b551e6a503157eaf8d',
            fault='70f0f91d783b0c815c713ad8f59a5f5f2c66dd948c2ebc871618e18b3bb3e6f3',
            p1='6c0c772a8ab6b602efab9b3522b4bb1024e72ac8009f1188f70af04e6981e70a')


def digest(f):
    with Path(f).open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def read(f):
    return json.loads(Path(f).read_bytes())


def put(f,data):
    Path(f).write_text(json.dumps(data,sort_keys=True,indent=2)+'\n')


def need(ok,msg):
    if not ok:
        raise ValueError(msg)


def copy(f,g):
    g.parent.mkdir(parents=True,exist_ok=True)
    shutil.copyfile(f,g)
    if f.stat().st_mode & 0o111:
        g.chmod(0o755)


def inventory(root):
    return {str(f.relative_to(root)):[f.stat().st_size,digest(f)] for f in sorted(root.rglob('*')) if f.is_file()}


def parent(name):
    root = P if name=='p1' else W/('fault-final' if name=='fault' else name)/'e'
    need(digest(root/'manifest.json')==PINS[name],name+' manifest')
    return root,read(root/'manifest.json')


def check(f,root,index):
    need(index[str(f.relative_to(root))]==[f.stat().st_size,digest(f)],str(f))


def prepare(root):
    sys.path[:0]=[str(TOOLS/'d1'),str(TOOLS/'matrix')]
    import package, build
    old,idx = parent('matrix')
    _,p1 = parent('p1')
    e = root/'matrix'
    e.mkdir()
    for key in idx:
        if key.split('/')[0] in ('inputs','roster.json','samples.json','photos','refs','refs-fetch.py',
                                 'parents','decoder.so'):
            check(old/key,old,idx)
            copy(old/key,e/key)
    for arch in ARCH:
        d=e/arch
        sdk=P/arch/'P1/candidate'
        need(digest(sdk/'sdk.tar.gz')==SDK[arch],'P1 digest')
        package.verify(sdk)
        for k in ('build.json','package.json','sdk.tar.gz','sdk/lib/'+LIB,'sdk/lib/'+AR):
            check(sdk/k,P,p1)
        with tarfile.open(sdk/'sdk.tar.gz') as t:
            for k in (LIB,AR):
                blob=t.extractfile('sdk/lib/'+k).read()
                need(blob==(sdk/'sdk/lib'/k).read_bytes(),'SDK extraction')
                (d/'B').mkdir(parents=True,exist_ok=True)
                (d/'B'/k).write_bytes(blob)
        for k in idx:
            if not k.startswith(arch+'/'):
                continue
            rel=k.split('/',1)[1]
            if rel.startswith(('A/','B/','parent-d1-candidate','parent-d1-frozen')) or rel in ('sdk.tar.gz','used-B.a','build.json'):
                continue
            check(old/k,old,idx)
            copy(old/k,e/k)
        b=read(old/arch/'build.json')
        for k in ('build.json','package.json'):
            copy(sdk/k,d/('parent-d1-candidate-'+k))
        copy(sdk/'sdk.tar.gz',d/'sdk.tar.gz')
        for p in ('A','B'):
            dst=d/p
            if p=='A':
                for k in (LIB,AR):
                    check(old/arch/p/k,old,idx)
                    copy(old/arch/p/k,dst/k)
            b[p]['sharp']=build.bind(dst/LIB,b[p]['sharp']['path'],True,False)
            b[p]['archive']=digest(dst/AR)
            copy(dst/AR,d/AR)
            for who in ('direct','webp'):
                link=read(old/arch/'A'/(who+'-link.json'))
                link['cwd']=str(d)
                need(digest(link['argv'][0])==b['compiler'],'compiler')
                r=subprocess.run(link['argv'],env=link['env'],cwd=d,capture_output=True,check=True)
                put(dst/(who+'-link.json'),link)
                put(dst/(who+'-inputs.json'),{f:digest(d/f) for f in link['argv'] if f.endswith(('.o','.a'))})
                for channel in ('stdout','stderr'):
                    (dst/(who+'-link.'+channel)).write_bytes(getattr(r,channel))
                (d/('s'+who)).rename(dst/who)
                (d/(who+'.map')).rename(dst/(who+'.map'))
                if p=='A':
                    check_hash=idx[arch+'/A/'+who][1]
                    need(digest(dst/who)==check_hash,'original S1 application')
                b[p][who]=build.bind(dst/who,b[p][who]['path'],True,who=='webp')
        (d/AR).rename(d/'used-B.a')
        put(d/'build.json',b)
        put(d/'parent-d1-frozen-selection.json',dict(archive=SDK[arch],build_id=read(sdk/'build.json')['build_id'],
            candidate=b['B']['sharp']['sha256'],original=b['A']['sharp']['sha256'],authority=PINS['p1']))
        runtime=e/'parents'/arch/'runtime.json'
        obj=read(runtime)
        obj['B'][b['B']['sharp']['path']].update(sha256=digest(d/'B'/LIB),size=(d/'B'/LIB).stat().st_size)
        put(runtime,obj)
        diag=e/'diagnostic'/arch
        lib=P/'regression'/('arm' if arch=='aarch64' else '')/'libsharpyuv.rlib'
        check(lib,P,p1)
        copy(lib,diag/lib.name)
        args=[shutil.which('rustc'),'--edition=2024','--target='+arch+'-unknown-linux-gnu','-O',
              '--extern','sharpyuv=libsharpyuv.rlib',str(TOOLS/'matrix/select.rs'),'-o','select']
        runner=[]
        if arch=='aarch64':
            args.append('-Clinker=/workspace/arch/armcc')
            runner=[shutil.which('qemu-aarch64'),'-cpu','cortex-a72','-L','/workspace/arch/guest','-U','LD_LIBRARY_PATH']
        subprocess.run(args,check=True,cwd=diag)
        stats=subprocess.check_output(runner+['./select'],cwd=diag)
        (diag/'stats.csv').write_bytes(stats)
        put(diag/'command.json',dict(argv=args,runner=runner,lib=digest(lib),rustc=digest(args[0])))
        for n in (1,2,3):
            need(digest(diag/f'scan{n}.rgba')==digest(e/f'inputs/scan{n}.rgba'),'rescan sample')
    binaries=read(old/'freeze.json')['binaries']
    for k in binaries:
        need(digest(k)==binaries[k],'machine change '+k)
    for k in ('matrix/batch.py','matrix/vm.py','matrix/guest.py','matrix/init','d1/observe.py'):
        need(digest(TOOLS/k)==idx['tools/'+k][1],'observer change '+k)
    put(e/'screen-lock.json',dict(files=inventory(e),binaries=binaries,time=time.time_ns(),pins=PINS,
        tools={k:digest(TOOLS/k) for k in ('matrix/batch.py','matrix/vm.py','matrix/guest.py','matrix/init',
        'matrix/schedule.py','matrix/select.rs','d1/observe.py','recheck/setup.py')}))
    print('ready',digest(e/'screen-lock.json'))


if __name__=='__main__':
    prepare(Path(sys.argv[1]).resolve())

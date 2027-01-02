# SPDX-License-Identifier: BSD-3-Clause
"""Compile only the external test consumers. Keep pre-existing providers and WebP archives."""
from pathlib import Path
import shutil
import subprocess
import sys

from spec import ARCH, ROOTS, WEB, WEB_API, SHARP, read, write, need, digest, sha, schedule

HERE = Path(__file__).resolve().parent
W = Path('/workspace')
sys.path[:0] = [str(HERE.parent/d) for d in ('matrix','d1','static')]
import build
import capture


def symbol(f,logical,name,va):
    off, = [o+va-v for o,v,n in capture.elf_offsets(f) if v<=va<v+n]
    return dict(path=logical,fn=name,va=va,offset=off)


def rust(f,obj,pipeline=False):
    names = ['sharpyuv_c::buffer','__rust_alloc','__rdl_alloc']
    if pipeline:
        names[0]='sharpyuv::engine::Pipeline::new'
    table = Path(str(f)+'.nm').read_text()
    aux = []
    for name in names:
        values = [int(line.split()[0],16) for line in table.splitlines() if line.split()[2:]==[name]]
        need(len(values)==(2 if name==names[0] and not pipeline else 1),'Rust site '+name)
        for i,va in enumerate(values):
            key = 'buffer'+str(i) if name==names[0] else name
            aux.append(symbol(f,obj['path'],key,va))
    if pipeline:
        import provenance
        aux[0]['fn']='pipeline'
        va=provenance.workspace(f,aux[0],f.parent.parent.name)
        aux.append(symbol(f,obj['path'],'grow',va))
    obj['rust'] = aux


def prepare(e):
    e.mkdir()
    m = W/'matrix/e'
    manifest = read(m/'manifest.json')
    need(digest(m/'manifest.json')==read(m/'seal.json')['sha256'],'matrix envelope')
    def copy(name):
        f = m/name
        need(manifest[name]==[f.stat().st_size,digest(f)],name)
        (e/name).parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(f,e/name)
    for name in manifest:
        if name.startswith('parents/') or name=='decoder.so':
            copy(name)
    ref = HERE.parents[1]/'target/reference/libwebp-1.6.0'
    build.HERE = HERE
    build.WEB_API = WEB_API
    for a,base in ARCH.items():
        d = e/a
        parent = W/('m2/verified/x86' if a=='x86_64' else 'arch/verified/arm-static')
        cc = '/usr/bin/cc' if a=='x86_64' else '/workspace/arch/armcc'
        build.build(d,parent,cc,ref)
        b = read(d/'build.json')
        for name in manifest:
            if name.startswith((a+'/parent-',a+'/F0-')) or name in (a+'/sdk.tar.gz',a+'/enter'):
                copy(name)
        source = read(d/'parent-d1-upstream-source.json')
        for path in ('src/enc/picture_csp_enc.c','src/enc/webp_enc.c','src/enc/picture_enc.c',
                     'sharpyuv/sharpyuv.c','sharpyuv/sharpyuv.h'):
            need(digest(ref/path)==source[path][1],'upstream '+path)
            if a=='x86_64':
                (e/'sources'/path).parent.mkdir(parents=True,exist_ok=True)
                shutil.copyfile(ref/path,e/'sources'/path)
        commit = read(d/'parent-d1-candidate-build.json')['commit']
        (d/'lib.rs').write_bytes(subprocess.check_output(['git','show',commit+':capi/src/lib.rs'],cwd=HERE))
        libc = next((W/'m2'/base/'initrd/target/usr/lib').glob('*/libc.so.6'))
        shutil.copyfile(libc,d/'libc.so.6')
        raw = subprocess.check_output(['nm','-D',libc],text=True)
        (d/'libc.nm').write_text(raw)
        va, = [int(l.split()[0],16) for l in raw.splitlines() if ' malloc@@' in l]
        b['malloc'] = symbol(libc,'/usr/lib/'+libc.parent.name+'/libc.so.6','malloc',va)
        b['arch'] = a
        b['shared']['client'] = dict(path=b['cwd']+'/upstream/client',sha256=digest(d/'F0-shared'),symbols=[])
        shutil.copyfile(d/'F0-shared',d/'client')
        build.bind(d/'client',b['shared']['client']['path'],False,False)
        for p in ('A','B'):
            old = parent/'links'/p/'client'
            for key in ('client','link.map','binding.json'):
                shutil.copyfile(old/key,d/p/key)
            b[p]['client'] = build.bind(d/p/'client',b['cwd']+'/upstream/client',True,False)
        for who in ('direct','webp','sharp'):
            rust(d/'B'/(SHARP if who=='sharp' else who),b['B'][who])
        for f in ('4x2.rgba','5x5.rgba'):
            shutil.copyfile(parent/'d1/upstream'/f,d/f)
        build.put(d/'build.json',b)
        for grade in ROOTS:
            write(d/(grade+'.json'),schedule(b,grade))
    # Preserve the source image and the exact three distinct inputs including alpha.
    src = (e/'x86_64/5x5.rgba').read_bytes()
    need(len(src)==100 and src==(e/'aarch64/5x5.rgba').read_bytes(),'M1 image')
    data = bytearray()
    for k in range(3):
        for i in range(25):
            r,g,blue,_ = src[i*4:i*4+4]
            data.extend(((r+17*i+31*k)%256,(g+23*i+71*k)%256,(blue+11*i+89*k)%256,65+(i*13+41*k)%191))
    (e/'trio.rgba').write_bytes(data)
    write(e/'inputs.json',[sha(data[i:i+100]) for i in range(0,300,100)])
    print('Prepared',e)


if __name__=='__main__':
    prepare(Path(sys.argv[1]).resolve())

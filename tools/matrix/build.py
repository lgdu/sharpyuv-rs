# SPDX-License-Identifier: BSD-3-Clause
"""Freeze consumers and ELF offsets before bringing up the guests."""
from pathlib import Path
import hashlib
import json
import os
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent/'d1'))
import capture

LIB = 'libsharpyuv.so.0.1.2'
WEB = 'libwebp.so.7.2.0'
WEB_API = ['WebPEncode','WebPPictureSharpARGBToYUVA','WebPEncodeRGB','WebPEncodeRGBA','WebPPictureARGBToYUVA']
CONSUMERS = ['direct','webp']


def sha(f):
    return hashlib.sha256(f.read_bytes()).hexdigest()


def put(f, data):
    f.write_text(json.dumps(data, indent=2, sort_keys=True)+'\n')


def bind(f, installed, sharp, web):
    text = subprocess.check_output(['nm','-nC','--defined-only', f],text=True)
    f.with_name(f.name+'.nm').write_text(text)
    result = []
    if sharp:
        result += capture.parse_symbols(f, text, False)
    if web:
        for name in WEB_API:
            va, = [int(s.split()[0],16) for s in text.splitlines() if s.split()[-1:] == [name]]
            off, = [o+va-v for o,v,n in capture.elf_offsets(f) if v<=va<v+n]
            result.append(dict(fn=name,va=va,offset=off))
    for sym in result:
        sym['path'] = installed
    f.with_name(f.name+'.elf').write_bytes(subprocess.check_output(['readelf','-WlhdV',f]))
    return dict(path=installed, sha256=sha(f), symbols=result)


def build(out, parent, cc, ref):
    d1 = parent/'d1'
    dyn = d1/'dynamic'
    cwd = (dyn/'lib/pkgconfig/libwebp.pc').read_text().splitlines()[0].split('=')[1].removesuffix('/dynamic')
    out.mkdir(parents=True)
    env = dict(PATH=os.environ['PATH'],LC_ALL='C')
    def run(cmd, log):
        put(log.with_suffix('.json'),dict(cwd=str(out),argv=cmd, env=env))
        p = subprocess.run(cmd,cwd=out,env=env,capture_output=True)
        log.with_suffix('.stdout').write_bytes(p.stdout)
        log.with_suffix('.stderr').write_bytes(p.stderr)
        if p.returncode:
            raise RuntimeError(p.stderr.decode()[-1200:])
    source = json.loads((d1/'upstream/source.json').read_text())
    assert source['src/dsp/cpu.h'][1] == sha(ref/'src/dsp/cpu.h')
    link = out/'libwebp.a'
    shutil.copyfile(d1/'static/lib/libwebp.a',link)
    path = cwd+'/dynamic/lib/'
    info = dict(cwd=cwd, parent=sha(parent/'seal.json'), d1=sha(d1/'seal.json'),
                compiler=sha(Path(cc)), compiler_version=subprocess.check_output([cc,'--version'],text=True),
                webp_archive=sha(link), cpu_header=sha(ref/'src/dsp/cpu.h'),
                headers={str(f.relative_to(dyn)):sha(f) for f in (dyn/'include').rglob('*.h')})
    info['shared'] = {}
    for who in CONSUMERS:
        run([cc,'-std=c11','-Wall','-Wextra','-Werror','-O2','-DNDEBUG','-I',str(dyn/'include'),
             '-I',str(ref),'-c',str(HERE/(who+'.c')),'-o',who+'.o'],out/(who+'-compile'))
        run([cc,who+'.o','-L'+str(dyn/'lib'),'-Wl,-rpath-link,'+str(dyn/'lib'),'-Wl,-rpath,'+path[:-1],
             '-l'+('webp' if who=='webp' else 'sharpyuv'),'-o',who],out/(who+'-shared'))
        info['shared'][who] = bind(out/who,cwd+'/external/'+who,False,False)
    for f in [dyn/'lib'/WEB, dyn/'bin/cwebp']:
        shutil.copyfile(f,out/f.name)
        info['shared'][f.name] = bind(out/f.name,cwd+'/'+str(f.relative_to(d1)),False,f.name==WEB)
    for stage, folder in [('A',d1/'upstream'),('B',d1/'candidate/sdk/lib')]:
        dest = out/stage
        dest.mkdir()
        shutil.copyfile(folder/LIB,dest/LIB)
        shutil.copyfile(folder/'libsharpyuv.a',dest/'libsharpyuv.a')
        if stage == 'A':
            assert sha(dyn/'lib'/LIB) == sha(folder/LIB)
            assert sha(d1/'static/lib/libsharpyuv.a') == sha(folder/'libsharpyuv.a')
        shutil.copyfile(dest/'libsharpyuv.a',out/'libsharpyuv.a')
        info[stage] = dict(archive=sha(out/'libsharpyuv.a'), sharp=bind(dest/LIB,path+LIB,True,False))
        for who in CONSUMERS:
            args = [cc,who+'.o']+(['libwebp.a'] if who=='webp' else [])+[
                'libsharpyuv.a','-lm','-Wl,-Map='+who+'.map,--cref,-t,-t','-o','s'+who]
            put(dest/(who+'-inputs.json'), {f:sha(out/f) for f in args if f.endswith(('.a','.o'))})
            run(args,dest/(who+'-link'))
            (out/('s'+who)).rename(dest/who)
            (out/(who+'.map')).rename(dest/(who+'.map'))
            info[stage][who] = bind(dest/who,cwd+'/external/'+who,True,who=='webp')
    (out/'libsharpyuv.a').rename(out/'used-B.a')
    put(out/'build.json',info)


if __name__ == '__main__':
    build(Path(sys.argv[1]),Path(sys.argv[2]),sys.argv[3],Path(sys.argv[4]))

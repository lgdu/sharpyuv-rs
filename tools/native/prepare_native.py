#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Stage pre-existing library images. Only the new caller and clock are compiled."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

HERE=Path(__file__).resolve().parent
NOISE='9abec3bf8663d783248687566b366c93f3ec91d953af1f6424b27d0e62072264'
LOCK='278f8a3252d676f1c91db8664b48b72892dcc248e6c8666ba469bcd4fe7e0026'
F3='f28705375886f5d8096974881335f4d2dce4df6ed1d38f85dbf3aa7e256368a5'
GRADES=('D1','D2','S1')
SCHEDULE=['AB','BA']*3


def read(p):
    return json.loads(p.read_bytes())


def put(p, data):
    p.parent.mkdir(exist_ok=True,parents=True)
    with p.open('x') as out:
        json.dump(data,out,sort_keys=True,separators=(',',':'))
        out.write('\n')


def sha(p):
    with p.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()


def need(ok,reason):
    if not ok:
        raise ValueError(reason)


def files(base):
    return {str(p.relative_to(base)): [p.stat().st_size,sha(p)] for p in sorted(base.rglob('*'))
            if p.is_file() and not p.is_symlink()}


def copy(p,q):
    q.parent.mkdir(parents=True,exist_ok=True)
    shutil.copy(p,q)
    need(sha(q)==sha(p),'copy mismatch')


def compile_caller(pre,a):
    need(os.uname().sysname=='Linux' and os.uname().machine==a,'native compiler host')
    sys.path.insert(0,str(pre/'scan/tools/matrix'))
    import build
    d=pre/a
    b=read(d/'build.json')
    cc='/usr/bin/cc'
    out=pre/'photo'
    out.mkdir()
    src=(pre/'noise/client.c').read_text()
    src=src.replace('static const int widths','static int widths')
    src=src.replace('  pin(0);\n  for(int k=0;k<4;k++) {','''  CHECK(!strcmp(mode,"photo"));
  widths[3]=atoi(argv[3]); heights[3]=atoi(argv[4]);
  CHECK(widths[3]>0 && heights[3]>0 && widths[3]<=8192 && heights[3]<=8192);
  pin(atoi(argv[5]));
  for(int k=3;k<4;k++) {''')
    src=src.replace('CHECK(!strcmp(mode,"serial"));','CHECK(!strcmp(mode,"photo"));')
    src=src.replace('for(int i=0;i<6;i++) for(int j=0;j<3;j++) add(j,i<2,0);','')
    src=src.replace('add(3,i==0,0);','add(3,i==0,atoi(argv[5]));')
    (out/'webp.c').write_text(src)
    def run(cmd,log):
        p=subprocess.run([cc,*cmd],cwd=out,env={'PATH':'/usr/bin:/bin','LC_ALL':'C'},capture_output=True)
        need(not p.returncode,p.stderr.decode()[:1200])
        put(out/(log+'.json'),dict(argv=p.args,status=p.returncode))
        for key in ('stdout','stderr'):
            (out/(log+'.'+key)).write_bytes(getattr(p,key))
    flags=['-O2','-Wall','-Wextra','-Werror','-std=c11','-DNDEBUG']
    run([*flags,'../native/clock.c','-o','clock'],'clock-cc')
    run([*flags,'-I../scan/parents/'+a+'/include','-c','webp.c','-o','webp.o'],'compile')
    run(['webp.o','-L../'+a+'/link','-Wl,-rpath-link,../'+a+'/link',
         '-Wl,-rpath,'+b['cwd']+'/dynamic/lib','-lwebp','-o','webp'],'shared')
    path=b['cwd']+'/external/photos/webp'
    b['shared']['photo']=build.bind(out/'webp',path,False,False)
    os.link(d/'libwebp.a',out/'libwebp.a')
    for side in 'AB':
        base=out/side
        base.mkdir()
        os.link(d/side/'libsharpyuv.a',out/'libsharpyuv.a')
        put(base/'webp-inputs.json',{f:sha(out/f) for f in ('webp.o','libwebp.a','libsharpyuv.a')})
        run(['webp.o','libwebp.a','libsharpyuv.a','-lm','-Wl,-Map=webp.map,--cref,-t,-t','-o','swebp'],
            side+'/webp-link')
        for file in ('webp.map','libsharpyuv.a'):
            (out/file).rename(base/file)
        (out/'swebp').rename(base/'webp')
        b[side]['photo']=build.bind(base/'webp',path,True,True)
    put(pre/'build.json',b)


def material(pre,source,ab,workspace,a,*,stage_only=False):
    pre.mkdir(parents=True)
    for key,expected,src in [('noise',NOISE,source),('f3',F3,ab)]:
        need(sha(src/'manifest.json')==expected,key+' seal')
        copy(src/'manifest.json',pre/(key+'-manifest.json'))
    approved=read(source/'manifest.json')
    for name,meta in approved.items():
        if (name.startswith((a+'/', 'scan/tools/', 'scan/scans/', 'scan/parents/'+a+'/', 'noise/',
                             'inputs/','expected/'+a+'-','harness/d1/')) or
            name in ('scan/decoder.so','scan/roster.json','scan/'+a+'/F0-link.map')):
            need([ (source/name).stat().st_size,sha(source/name)]==meta,'frozen '+name)
            copy(source/name,pre/name)
    key='harness/matrix/batch.py'
    need(read(ab/'manifest.json')[key][1]==sha(ab/key),'prior observer')
    copy(ab/key,pre/key)
    lock=workspace/'argb-noise/f3-lock.json'
    need(sha(lock)==LOCK,'photo roster')
    copy(lock,pre/'lock.json')
    roster=read(lock)
    need(sha(pre/a/'sdk.tar.gz')==roster['sdk'][a]['sdk'],'SDK')
    for p in roster['historical']['samples']:
        if p.get('photo'):
            for ext in ('rgba','png'):
                f=p['name']+'.'+ext
                src=workspace/'matrix/e/inputs'/f
                need(sha(src)==p['photo'][ext],'photo '+f)
                if (pre/'inputs'/f).exists():
                    need(sha(pre/'inputs'/f)==sha(src),'duplicate '+f)
                else:
                    copy(src,pre/'inputs'/f)
    arm=a=='aarch64'
    src=workspace/'m2'/('arm3' if arm else 'has3')/'initrd/target'
    shutil.copytree(src,pre/'runtime',symlinks=True)
    parent=workspace/('arch/verified/arm-static' if arm else 'm2/verified/x86')/'d1/dynamic'
    shutil.copytree(parent,pre/'install',symlinks=True)
    for x in HERE.glob('*'):
        if x.is_file():
            copy(x,pre/'native'/x.name)
    if not stage_only:
        compile_caller(pre,a)


def layout(pre,base,a,g):
    b=read(pre/'build.json')
    target=base/b['cwd'][1:]
    shutil.copytree(pre/'runtime',base,symlinks=True)
    if g=='D1':
        # The minimal tree already includes the sealed, read-only executable.
        need(sha(pre/'install/bin/cwebp')==sha(target/'dynamic/bin/cwebp'),'D1 cwebp identity')
        shutil.copytree(pre/'install',target/'dynamic',dirs_exist_ok=True,symlinks=True,
                        ignore=shutil.ignore_patterns('*.so','*.so.*','cwebp'))
        for f in (pre/'install/lib').glob('libwebpdecoder.so*'):
            dest=target/'dynamic/lib'/f.name
            if f.is_symlink():
                dest.symlink_to(os.readlink(f))
            else:
                copy(f,dest)
    if g=='S1':
        (target/'dynamic').rename(base.parent/'unused')
        (target/'upstream/client').rename(base.parent/'normal')
        copy(pre/a/'F0-static',target/'upstream/client')
    (target/'out').mkdir()
    (target/'inputs').mkdir()
    for name in (pre/'inputs').iterdir():
        if name.is_file():
            copy(name,target/'inputs'/name.name)
    for who in ('direct','webp','photo'):
        item=b['shared' if g!='S1' else 'A'][who]
        path=(pre/'photo' if who=='photo' else pre/a)
        source=path/('A' if g=='S1' else '')/('webp' if who=='photo' else who)
        copy(source,base/item['path'][1:])
    return target


if __name__=='__main__':
    e,source,ab,workspace=map(lambda x: Path(x).resolve(),sys.argv[1:5])
    a=os.uname().machine
    need(a in ('x86_64','aarch64'),'native Linux only')
    material(e/'pre',source,ab,workspace,a)
    print('prepared',a,sha(e/'pre/build.json'))

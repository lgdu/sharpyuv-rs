# SPDX-License-Identifier: BSD-3-Clause
"""Acquire only immutable P0 inputs. No compiler or linker is used."""
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from sites import ARCHES, GRADES, DSO, PARENT, RECEIPT, locate, need, put, read, sha

HERE=Path(__file__).resolve().parent
ROOT=Path('/workspace')


def tree(root):
    return {str(f.relative_to(root)):[f.stat().st_size,sha(f)]
            for f in sorted(root.rglob('*')) if f.is_file()}


def jobs(e,a,g,prior,bindings):
    selected=[]
    for job in prior:
        c=job['case']
        if job['stage']!='B' or job['phase']!='F1' or c['config']!='main':
            continue
        if (c['group']=='rescan' or (c['sample']=='kodim01' and c['entry']=='encode')
                or (c['sample']=='4x2' and not c['hit'])):
            selected.append((job,c['entry']))
            if c['entry']=='convert':
                selected.append((job,'options'))
    for stage,phase in [('cal','F1'),('B','F1'),('overlap','F1'),('B','F2')]:
        for j,entry in selected:
            c=j['case']
            if stage=='cal' and c['group']!='rescan':
                continue
            if stage=='overlap' and not (entry=='encode' and c['sample'] in ('scan2','scan3')):
                continue
            i=j['index']+(1000 if entry=='options' else 0)
            uid=f'{stage}-{phase}-{i:04d}'
            args=j['argv'][:]
            if entry=='options':
                args[1]=entry
            args[-1]=args[-1].rsplit('/',1)[0]+'/'+uid
            key=c['consumer'] if g=='S1' else 'sharp'
            residue=stage=='cal' and entry=='encode' and c['sample']=='scan3'
            yield dict(id=uid,stage=stage,phase=phase,index=i,case=dict(c,entry=entry,phase=phase),
                       reference=j['id'],exe=j['exe'],argv=args,sites=bindings[key]['sites'],
                       omit='residue' if residue else '')


def setup(x,receipt,e):
    need(sha(x/'manifest.json')==PARENT and sha(receipt)==RECEIPT,'P0 anchors')
    manifest=read(x/'manifest.json')
    p=x/'matrix'
    e.mkdir(parents=True)
    def copy(src,relative=None):
        if src.is_dir():
            for f in src.rglob('*'):
                if f.is_file():
                    copy(f)
            return
        rel=str(src.relative_to(p))
        need(manifest['matrix/'+rel]==[src.stat().st_size,sha(src)],'unsealed '+rel)
        dst=e/(relative or rel)
        if not dst.exists():
            dst.parent.mkdir(parents=True,exist_ok=True)
            shutil.copy(src,dst)
    for name in [*ARCHES,'tools','parents','diagnostic','decoder.so','p1-manifest.json',
                 'samples.json','preflight.json','freeze.json','roster.json','independent.json']:
        copy(p/name)
    copy(p/'inputs/kodim01.png')
    for f in (p/'photos').glob('kodim01.*'):
        copy(f)
    shutil.copytree(HERE,e/'scans',ignore=shutil.ignore_patterns('__pycache__'))
    for name in ['batch.py','guest.py']:
        dest=e/'tools/matrix'/name
        dest.rename(dest.with_suffix('.p0'))
        shutil.copy(e/'scans'/name,dest)
    shutil.copy(x/'manifest.json',e/'parent.json')
    shutil.copy(receipt,e/'p0.json')
    shutil.copytree(HERE.parents[1]/'capi/src',e/'adapter')
    sys.path.insert(0,str(e/'tools/matrix'))
    import schedule
    tools={str(Path(sys.executable)):sha(Path(sys.executable))}
    for f in ('/lib/x86_64-linux-gnu/libc.so.6','/lib64/ld-linux-x86-64.so.2'):
        tools[f]=sha(Path(f))
    for name in ('cpio','tar','bash','find','zstd'):
        f=Path(shutil.which(name))
        tools[str(f)]=sha(f)
    for a in ARCHES:
        src=ROOT/'m2'/('arm3' if a=='aarch64' else 'has3')
        vm=read(src/'raw/vm.json')
        args=vm['command']
        for f in (Path(args[0]),Path(args[args.index('-kernel')+1]),
                  src/'initrd/usr/bin/gdb',src/'initrd/usr/bin/python3'):
            tools[str(f)]=sha(f)
            need(tools[str(f)]==read(e/'freeze.json')['binaries'].get(str(f),vm['files'].get(str(f))),
                 'runtime drift '+str(f))
        obj=Path(shutil.which(a+'-linux-gnu-objdump'))
        tools[str(obj)]=sha(obj)
        bindings={}
        for key in ('sharp','webp','direct'):
            loc=bindings[key]=locate(e,a,key)
            binary=e/a/'B'/(DSO if key=='sharp' else key)
            target=e/'locations'/a
            target.mkdir(exist_ok=True,parents=True)
            with (target/(key+'.S')).open('xb') as out:
                for pc,length in [(loc['argb8'],0xa00),(loc['sample'],0xc00),
                                  *((s['va'],0x140) for s in loc['sites'])]:
                    subprocess.run([str(obj),'-dC','--start-address='+str(pc),
                                    '--stop-address='+str(pc+length),str(binary)],stdout=out,check=True)
        put(e/'locations'/a/'sites.json',bindings)
        for g in GRADES:
            label=a+'-'+g
            filename=label+'.json'
            copy(p/'expected'/filename,'prior/expected/'+filename)
            prior=read(p/'expected'/filename)
            todo=list(jobs(e,a,g,prior,bindings))
            put(e/'expected'/filename,todo)
            screen=schedule.calibration(p,a,g)+schedule.cases(e,a,g,'screen')
            put(e/'checks'/filename,screen)
            for j in screen+todo:
                copy(p/'inputs'/j['case']['input'])
            for j in todo:
                if j['stage']!='B':
                    continue
                for provider in ('A','B'):
                    uid=provider+'-'+j['phase']+'-'+j['reference'].split('-')[-1]
                    base=p/'raw'/label
                    for name in ('trace.json','receipt.json','stdout','stderr'):
                        copy(base/uid/name,'prior/'+label+'/'+uid+'/'+name)
                    copy(base/(uid[:4]+'.json'),'prior/'+label+'/'+uid[:4]+'.json')
                    receipt0=read(base/uid/'receipt.json')
                    for kind in ('output','rgba'):
                        if kind in receipt0:
                            copy(p/'blobs'/receipt0[kind][0])
            print(label,len(screen),len(todo))
    put(e/'approval.json',dict(version='M3-P1-§6-v0.7.1',parent=PARENT,receipt=RECEIPT,
        python=sys.version,binaries=tools,approved=tree(e),time=time.time_ns(),
        scope='scan counter only. No F3. No new P0 verdict. Linux TCG.'))
    for f in e.rglob('*'):
        if f.is_file():
            f.chmod(f.stat().st_mode & ~0o222)
    print('frozen',sha(e/'approval.json'))


if __name__=='__main__':
    setup(*(Path(v).resolve() for v in sys.argv[1:]))

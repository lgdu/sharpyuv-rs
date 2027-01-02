# SPDX-License-Identifier: BSD-3-Clause
import os
from pathlib import Path
import shutil
import sys
import time
from prepare_native import GRADES,read,sha,put,copy,files,need,layout

POLICY=dict(version='M3-native-1',stages=['functional','noise','main','repeat'],
            pairs=6,order=['LR','RL']*3,reference='maximum symmetric per-pair A/A deviation, round up ppm',
            test='median and >=5/6 strictly outside, reciprocal for savings, same direction both blocks',
            primary='equal-weight geometric mean of 26 paired WebPEncode ratios, per pair',
            regression='retain each photo, CLI and legacy metric; never waive a persistent regression',
            incomplete='no performance finding on missing identity, coverage, output or interval evidence',
            retry='missing procfs sample only: discard and restart child up to 3 times, preserve attempts',
            legacy=['serial','duo','rgb','bgra','pad'],clock='CLOCK_MONOTONIC',
            freeze='no pooling between machines, groups, phases or blocks')


def jobs(pre,a,g,b,cpus):
    from copy import deepcopy
    old=read(pre/'expected'/(a+'-'+g+'.json'))
    photos=[r for r in read(pre/'lock.json')['historical']['samples'] if 'photo' in r]
    root=b['cwd']
    prefix=root+'/inputs/'
    def assign(j):
        j['cpu']=cpus[0] if j['case']['consumer'] in ('photo','cwebp') else 0
        return j
    def setup(p,phase):
        source=[assign(deepcopy(j)) for j in old if j['stage']==p and j['phase']==phase]
        for entry in photos:
            n=entry['name']
            for role in ['photo']+(['cwebp'] if g!='S1' and n!='kodim01' else []):
                mode='photo_'+n if role=='photo' else n
                uid=p+'-'+phase+'-'+mode
                app=b[p if g=='S1' else 'shared'][role]
                ext='rgba' if role=='photo' else 'png'
                inp=n+'.'+ext
                case=dict(consumer=role,provider=p,sample=n,input=inp,files=[inp],arch=a,
                          grade=g,digest=entry['photo'][ext])
                args=(['photo','check',entry['width'],entry['height'],str(cpus[0]),prefix+inp]
                      if role=='photo' else ['-quiet','-q','75','-m','4','-sharp_yuv',prefix+inp,'-o'])
                source.append(assign(dict(case=case,id=uid,stage=p,phase=phase,mode=mode,
                                          exe=app['sha256'],argv=[app['path'],*args,root+'/out/'+uid])))
        return source
    selected={p:setup(p,'F1') for p in 'AB'}
    seq=[assign(j) for j in old if j['stage']=='F0']
    for p in 'AB':
        seq.extend(selected[p]+setup(p,'F2'))
    seq.extend(assign(j) for j in old if j['stage']=='post')
    for j in setup('A','F2'):
        j.update(stage='return',id='return'+j['id'][1:])
        j['argv'][-1]=root+'/out/'+j['id']
        seq.append(j)
    yield 'functional',seq
    for block in ('noise','main','repeat'):
        timed=[]
        phase='AA' if block=='noise' else 'F3'
        for family in ('legacy','corpus'):
            for i,order in enumerate(POLICY['order']):
                for which in order:
                    p='A' if which=='L' or phase=='AA' else 'B'
                    stage=family+str(i)+which
                    for template in selected[p]:
                        mode=template['mode']
                        if (family=='legacy')!=(mode in POLICY['legacy']):
                            continue
                        item=deepcopy(template)
                        uid=block+'-'+stage+'-'+mode
                        item.update(stage=stage,phase=phase,id=uid,slot=which,pair=i,family=family)
                        item['argv'][-1]=root+'/out/'+uid
                        if item['case']['consumer']!='cwebp':
                            item['argv'][2]='measure'
                        timed.append(item)
        yield block,timed


def environment():
    return dict(ns=time.time_ns(),monotonic=time.monotonic_ns(),uname=list(os.uname()),
                cpu=Path('/proc/cpuinfo').read_text(),affinity=sorted(os.sched_getaffinity(0)),
                quota=Path('/sys/fs/cgroup/cpu.max').read_text(),usage=Path('/sys/fs/cgroup/cpu.stat').read_text(),
                boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip(),
                uid_map=Path('/proc/self/uid_map').read_text(),python=sys.version)


def setup(e):
    pre=e/'pre'
    a=os.uname().machine
    b=read(pre/'build.json')
    need(a in ('x86_64','aarch64') and os.uname().sysname=='Linux','native Linux')
    for src in Path(__file__).resolve().parent.glob('*'):
        if src.is_file() and src.parent!=pre/'native':
            copy(src,pre/'native'/src.name)
    targets=sorted(os.sched_getaffinity(0))
    need(targets[:2]==[0,1],'legacy affinity')
    for i,g in enumerate(GRADES):
        cpus=[targets[2+i] if len(targets)>=5 else targets[0],1]
        for block,items in jobs(pre,a,g,b,cpus):
            put(pre/'jobs'/g/(block+'.json'),items)
    put(pre/'policy.json',POLICY)
    code=(pre/'harness/matrix/batch.py').read_text()
    head=code[:code.index("plan=json.loads(")].replace("'/tools/d1'","str(pre/'harness/d1')")
    guards=code[code.index('cache={}'):code.index('def measure(')]
    profile=code[code.index('def profile('):code.index("last='A'")]
    script='from pathlib import Path\nimport os\npre=Path(os.environ["NATIVE_DIR"])/"pre"\n'
    script+=head+guards+profile+(pre/'native/session.py').read_text()
    compile(script,'batch.py','exec')
    (pre/'batch.py').write_text(script)
    tools=[sys.executable,shutil.which('gdb'),shutil.which('unshare'),'/usr/bin/cc','/usr/bin/nm',
           '/usr/bin/readelf','/usr/bin/ld','/usr/bin/as','/usr/bin/zstd']
    for line in __import__('subprocess').check_output(['ldd',tools[1]],text=True).splitlines():
        for word in line.split():
            if word.startswith('/'):
                tools.append(word)
    entries={str(p.relative_to(pre)):os.readlink(p) for p in pre.rglob('*') if p.is_symlink()}
    put(e/'approval.json',dict(machine=environment(),tools={p:sha(Path(p)) for p in tools},
        inputs=files(pre),links=entries,architecture=a,grades=GRADES,
        session='one GDB session per grade per block, separate private process roots',
        host='native child processes, no emulator or binfmt interpreter',created=time.time_ns()))
    for f in pre.rglob('*'):
        if f.is_file() and not f.is_symlink():
            f.chmod(f.stat().st_mode & ~0o222)
    (e/'approval.json').chmod(0o444)
    print('frozen',sha(e/'approval.json'),flush=True)


if __name__=='__main__':
    setup(Path(sys.argv[1]).resolve())

# SPDX-License-Identifier: BSD-3-Clause
"""Recheck actual startup, loader, policy transitions and restricted-CPU sequences."""
from setup import ARCH,LIB,SDK,PINS,read,digest,need,TOOLS
from pathlib import Path
import sys


def deployment(e):
    extra=e/'extra'
    sys.path.insert(0,str(TOOLS/'d2'))
    import check_run
    import common
    import deployment as elf
    result={}
    boots=set()
    cold={}
    for model,a in common.MODELS.items():
        d=extra/'roots'/a
        for g in ('D1','D2'):
            key=g+'-'+model
            raw=extra/'deploy'/key
            cfg=read(raw/'plan.json')
            need(cfg==read(d/(key+'.json')) and cfg['selection']['archive']==SDK[a],'deployment lock')
            r=check_run.compute_vm(raw,d,model,g)
            # The shared D2 parser has component-only scope strings. State the actual layout here.
            r.pop('scope')
            r['deployment']=g
            need(r['counts']==dict(F0=37,F1=21,F2=21) and len(r['checks'])==15 and
                 len(r['primary'])==6 and len(r['isolation'])==4 and
                 sum(t['case']=='version' and t['phase']=='F1' for t in r['requests'])==3,'runtime roster')
            entries=read(raw/'expected.json')['A']
            headers=any(name.endswith('.h') for name in entries)
            need(headers==(g=='D1') and not any(f.endswith(('.a','.rs')) for f in entries),'install mode')
            if g=='D1':
                real=d/'dynamic/lib/libwebpdecoder.so.3.2.0'
                wrong=d/'dynamic/lib/libwebp.so.7.2.0'
                need(digest(real)!=digest(wrong),'decoder control inputs')
                check_run.reject('different observer decoder',elf.observer_decoder,r['codec']['decoder'],
                                 {'libwebpdecoder.so.3':real.name},wrong,real)
                r['decoder_control']='different observer decoder'
                for k,v in common.tree(d/'dynamic').items():
                    need(entries[cfg['cwd']+'/dynamic'+k]==v,'original layout '+k)
            else:
                need(not any(k.endswith(('.pc','.cmake')) or '/bin/' in k and not k.endswith('/cwebp')
                             for k in entries),'minimal runtime')
            boot=r['runtime']['boot']
            need(boot not in boots and r['runtime']['glibc']==cfg['glibc'],'different guest')
            boots.add(boot)
            if a=='x86_64':
                avx=int(model=='Haswell-noTSX')
                image=read(raw/'image.json')
                results=raw/'results'
                r['isa']=read(results/'isa.json')
                need(r['isa']==dict(cpuid_avx2=avx,xcr0_low=7,vpaddd_sigill=1-avx)
                     and image['/isa']['sha256']==digest(d/'isa'),'instruction witness')
                sizes=['1x1','3x17','17x3','4x4','15x1092','16x1024','17x964','1024x768']
                r['cold']={}
                for stage in ['A','B','rollback']:
                    folder=results/stage
                    files=read(folder/'binding.json')['files']
                    previous=read(folder/'after.json')['ns']
                    for size in sorted(sizes):
                        q=read(folder/(size+'.json'))
                        file=folder/(size+'.webp')
                        data=file.read_bytes()
                        args=[files['cwebp']['path'],'-quiet','-q','75','-m','4','-sharp_yuv',
                              cfg['cwd']+'/'+size+'.png','-o',cfg['cwd']+'/extra.webp']
                        need(q['files']==files and q['argv']==args and q['status']==0 and q['pid']>0
                             and q['env']==dict(x.split('=',1) for x in cfg['env'])
                             and previous<q['start']<q['end'] and q['output']==digest(file)
                             and q['source']==digest(d/'pictures'/(size+'.png'))==
                             image['/pictures/'+size+'.png']['sha256'],'cold process')
                        need(data[:4]==b'RIFF' and data[8:12]==b'WEBP' and
                             len(data)==int.from_bytes(data[4:8],'little')+8 and
                             cold.setdefault(size,data)==data,'cold encode')
                        r['cold'][stage+'/'+size]=q
                        previous=q['end']
            result[key]=r
    need(len(result)==6 and len(boots)==6,'deployment set')
    return result


def sequences(e,name):
    v=e/name
    sys.path.insert(0,str(v/'tools/acceptance'))
    import sequence
    lock=read(v/'freeze.json')
    source=read(e/'extra/roots/x86_64/p1-manifest.json')
    parent=read(v/'parent-lock.json')
    need(source['smoke/freeze.json'][1]==digest(v/'parent-lock.json'),'series original freeze')
    new={'tools/acceptance/cpu_extra.py'}
    if name=='ivy':
        new.update(['tools/acceptance/sequence.py','tools/fault/provenance.py',
                    'tools/recheck/queue.py','tools/recheck/setup.py'])
    approved={k for k in parent['files'] if not (name=='ivy' and k.startswith('aarch64/'))}
    need(set(lock['files'])==approved|new|{'parent-lock.json'},'series input set')
    for key in approved|new:
        f=v/key
        measured=[f.stat().st_size,digest(f)]
        need(measured==lock['files'][key],'current series freeze '+key)
        if key in new:
            need(measured[1]==digest(TOOLS/key.removeprefix('tools/')),'approved P1 collector '+key)
        else:
            need(source['smoke/'+key]==parent['files'][key]==measured,'series input '+key)
    result={}
    for a in ARCH[:1] if name=='ivy' else ARCH:
        model='IvyBridge' if name=='ivy' else ('Haswell-noTSX' if a=='x86_64' else 'cortex-a72')
        for grade in ['D1','D2','S1']:
            label=a+'-'+grade
            vm=v/'raw'/label
            cmd=read(vm/'vm.json')['command']
            need(cmd[cmd.index('-cpu')+1]==model and cmd[cmd.index('-accel')+1]=='tcg' and
                 cmd[cmd.index('-nic')+1]=='none','series isolation')
            r=sequence.assess(v,a,grade,vm)
            records=r['observed']
            r['kernels']={}
            r['phases']={}
            for stage in ('A','B','swap' if grade=='S1' else 'rollback'):
                policies=[k for k in records if '-'+stage+'-F0-' in k]
                if stage!='swap':
                    need(all(any(k.endswith('-'+s) for k in policies)
                             for s in ['cold','policy','concurrent','known','hundred','zero','error']),
                         'policy coverage')
                for phase in ['F1','F2']:
                    key,=[k for k in records if k.endswith('-'+stage+'-'+phase+'-series')]
                    rows=records[key]['records']
                    need(len(rows)==106 and [row['id'] for row in rows if row['expected']]==[1,3,4,5,105,106],
                         'fresh, preconverted, stale and overlapping requests')
                    if phase=='F1':
                        need(all(row['actual']==row['expected'] for row in rows),'observed conversions')
                        kernel,={x['kernel'] for x in rows if x['expected']}
                        expected=sequence.capture.expected_kernel(a=='aarch64',stage=='B','auto',model=='Haswell-noTSX')
                        need(kernel==expected and set(records[key]['controls'])=={'reuse100','ready','swapped'},
                             'dispatch and counterexamples')
                        r['kernels'][stage]=kernel
                    else:
                        need(all(row['actual'] is None for row in rows),'no inferred F2 counts')
                    r['phases'][stage+'-'+phase]=len(rows)
            result[label]=r
    need(set(result)=={d.name for d in (v/'raw').iterdir()},'series coverage')
    return result

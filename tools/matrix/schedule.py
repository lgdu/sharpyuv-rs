# SPDX-License-Identifier: BSD-3-Clause
"""Construct expected work. The independent reviewer never imports this module."""
import json
from pathlib import Path
from hashlib import sha256

def cases(e,arch,grade,scope):
    samples = json.loads((e/'samples.json').read_text())
    build = json.loads((e/arch/'build.json').read_text())
    cwd = build['cwd']
    env = 'linux-glibc-'+('cortex-a72' if arch=='aarch64' else 'Haswell-noTSX')+'-tcg'
    dynamic = grade != 'S1'
    rows = []
    def case(name,entry,config='main',repeat=1):
        s = samples[name]
        w,h = s['width'],s['height']
        direct = entry in ('convert','options')
        if entry=='cwebp' and not dynamic:
            return
        suffix = 'png' if entry=='cwebp' else 'rgb12' if name=='log100' else 'rgba'
        out = ('YUV' if direct else ('YUVA' if s['group']=='alpha' else 'YUV')
               if entry=='explicit' else 'WebP')
        hit = direct or (min(w,h)>=4 and entry not in ['rgb','rgba'] and config not in ('off','ready','lossless'))
        who = 'cwebp' if entry=='cwebp' else 'direct' if direct else 'webp'
        q = dict(q30=30,q95=95).get(config,75)
        m = dict(m0=0,m6=6).get(config,4)
        params = dict(quality=q,method=m,threads=int(config=='mt'),exact=int(config=='exact'),
                      lossless=int(config=='lossless'),preprocessing=4 if config=='compat' else 0,
                      sharp=int(config not in ('compat','off') and entry not in ('rgb','rgba')),
                      metadata='none',transfer='Log100' if name=='log100' else 'sRGB',
                      depth=12 if name=='log100' else 8,
                      matrix={'bt601':'601Limited','bt709':'709Limited','log':'601Full12','logwide':'601Full12'}.get(config,'WebP'))
        inp = name+'.'+suffix
        rows.append(dict(sample=name,width=w,height=h,group=s['group'],entry=entry,config=config,
                         params=params,arch=arch,environment=env,grade=grade,repeat=repeat,consumer=who,
                         input=inp,digest=s[suffix],pixels=s.get('rgba',s.get('rgb12')),output=out,hit=int(hit)))
    if scope=='screen':
        for name in ['stripes','redblue']:
            for entry in ('explicit','encode'):
                case(name,entry)
                case(name,entry,'off')
        for name in ['line','copy','wrong','gradient','alpha','hidden','hidden2','5x5','large','33x33','4x2']:
            case(name,'convert')
        for name in ['gradient','alpha','hidden','hidden2']:
            case(name,'explicit')
        for name in ['large','33x33']:
            case(name,'convert','wide')
        case('5x5','convert','bt601')
        for name in ['5x5','4x2','5x5']:
            case(name,'cwebp',repeat=1+sum(r['entry']=='cwebp' and r['sample']==name for r in rows))
        case('5x5','cwebp','noasm')
        case('5x5','cwebp','off')
    else:
        for entry in ['convert','explicit','encode','cwebp']:
            for n,s in samples.items():
                if s['group'] not in ('pad','log'):
                    case(n,entry)
        for n in ['1x1','4x2','3x17','17x3','4x4','5x5']:
            case(n,'options')
            case(n,'cwebp','noasm')
        for entry in ['encode','cwebp']:
            for n in ['gallery1','stripes','redblue','gradient','hidden']:
                for mode in ['q30','q95','m0','m6','mt','exact']:
                    case(n,entry,mode)
            case('5x5',entry,'off')
        for mode in ['compat','lossless']:
            case('5x5','encode',mode)
        case('5x5','encode',repeat=2)
        case('5x5','encode','ready')
        case('5x5','encode',repeat=3)
        for entry in ['rgb','rgba']:
            case('5x5',entry,'off')
        for name in ['large','33x33','gradient','5x5']:
            case(name,'convert','wide')
        for mode in ['bt601','bt709','bgra']:
            case('5x5','convert',mode)
        for n in ['copy','wrong']:
            case(n,'convert')
    for mode in ['log','logwide']:
        case('log100','options',mode)
    rows.sort(key=lambda r:r['consumer'])
    stages = [('A1','F1'),('A2','F1')] if scope=='screen' else [
        (p,f) for p in (['A','B','rollback'] if dynamic else ['A','B']) for f in ['F1','F2']]
    jobs = []
    for stage,phase in stages:
        provider = 'B' if stage=='B' else 'A'
        for i,r in enumerate(rows):
            if stage=='rollback' and (r['sample'] not in ['5x5','4x2','log100','gallery1'] or
                                      r['config'] not in ['main','log','logwide','noasm'] or r['repeat']!=1):
                continue
            uid = f'{stage}-{phase}-{i:04d}'
            who = r['consumer']
            client = build['shared' if dynamic else provider][who]
            src = cwd+'/inputs/'+r['input']
            dest = cwd+'/out/'+uid
            if who=='cwebp':
                p=r['params']
                args=['-quiet','-q',str(p['quality']),'-m',str(p['method'])]
                if p['sharp']:
                    args.append('-sharp_yuv')
                if r['config'] in ['mt','noasm','exact']:
                    args.append('-'+r['config'])
                args += [src,'-o',dest]
            else:
                args=[r['entry'],r['config'],str(r['width']),str(r['height']),src,dest]
            jobs.append(dict(id=uid,stage=stage,phase=phase,index=i,case=dict(r,provider=provider,phase=phase,
                             scope='rollback' if stage=='rollback' else scope),
                             exe=client['sha256'],argv=[client['path'],*args]))
    return jobs


def calibration(e, arch, grade):
    d=e/arch
    b=json.loads((d/'build.json').read_text())
    cwd=b['cwd']
    client=d/('F0-static' if grade=='S1' else 'F0-shared')
    rows=[]
    for i,mode in enumerate(['one','zero','one','hundred','error','cold','policy','concurrent','one']):
        row = dict(consumer='client',provider='A',grade=grade,input='4x2.rgba',sample=mode,
                   digest=sha256((e/'inputs/4x2.rgba').read_bytes()).hexdigest(),scope='F0')
        uid=f'F0-F1-{i:04d}'
        rows.append(dict(id=uid,stage='F0',phase='F1',index=i,case=row,omit='residue' if i==8 else '',
                         exe=sha256(client.read_bytes()).hexdigest(),argv=[cwd+'/upstream/client',mode,
                         cwd+'/upstream/4x2.rgba',cwd+'/out/'+uid]))
    if grade!='S1':
        base=[j for j in cases(e,arch,grade,'screen') if j['case']['entry']=='cwebp']
        for i,(k,omit) in enumerate([(0,''),(1,''),(2,''),(1,'all'),(1,'convert'),(1,''),(0,'')],9):
            uid=f'F0-F1-{i:04d}'
            source=base[k]
            rows.append(dict(source,stage='F0',id=uid,index=i,omit=omit,case=dict(source['case'],scope='F0'),
                             argv=source['argv'][:-1]+[cwd+'/out/'+uid]))
    return rows

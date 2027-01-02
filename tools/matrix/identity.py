# SPDX-License-Identifier: BSD-3-Clause
"""Check the complete runtime tree, ELF link inputs, current executable and effective mappings."""
from pathlib import Path
from collections import defaultdict
import re
from events import capture,s_link
from screen import read
from planes import need
from roster import sha

WEB='libwebp.so.7.2.0'
SHARP='libsharpyuv.so.0.1.2'
ROOTS={'D1':'/installed','D2':'/target','S1':'/static'}

def static_sources(d,b,provider,who):
    """Reparse the original two GNU ld outputs. Neither archive may be inferred from its name."""
    a=d/provider
    link=read(a/(who+'-link.json'))
    need(link==read(d/'A'/(who+'-link.json')),'static command drift')
    inputs={who+'.o':sha((d/(who+'.o')).read_bytes()),'libsharpyuv.a':sha((a/'libsharpyuv.a').read_bytes())}
    if who=='webp':
        inputs['libwebp.a']=sha((d/'libwebp.a').read_bytes())
    need(inputs==read(a/(who+'-inputs.json')) and inputs['libsharpyuv.a']==b[provider]['archive']
         and inputs.get('libwebp.a',b['webp_archive'])==b['webp_archive'],'static input mismatch')
    argv=[who+'.o']+(['libwebp.a'] if who=='webp' else [])+[
        'libsharpyuv.a','-lm','-Wl,-Map='+who+'.map,--cref,-t,-t','-o','s'+who]
    need(link['argv'][1:]==argv,'S1 command')
    text=(a/(who+'.map')).read_text()
    members=s_link.selected(text,(a/(who+'-link.stdout')).read_text())
    s_link.sources(who,members)
    need(not any(name in (a/(who+'.elf')).read_text() for name in ['libwebp.so','libsharpyuv.so']),
         'unexpected dynamic dependency')
    spans=s_link.sections(text)
    assigned={s['fn']:s_link.owner(spans,s['va']) for s in b[provider][who]['symbols']}
    need(all(obj in members and obj.startswith('libwebp.a(' if name.startswith('WebP') else 'libsharpyuv.a(')
             for name,obj in assigned.items()),'wrong archive member')
    sharp=[m for m in members if m.startswith('libsharpyuv.a(')]
    if provider=='B':
        need(any('(sharpyuv_c.' in m for m in sharp) and all(not m.endswith('.c.o)') for m in sharp),
             'mixed static providers')
    else:
        need(all(m.endswith('.c.o)') for m in sharp),'non-C reference members')
    return dict(exe=b[provider][who]['sha256'],members=members,functions=assigned,map=sha(text.encode()))

def elf(d,f,item,arch):
    need(sha(f.read_bytes())==item['sha256'] and capture.machine(f)==arch,'ELF identity')
    table=(f.parent/(f.name+'.nm')).read_text().splitlines()
    names=defaultdict(list)
    for line in table:
        fields=line.split(None,2)
        if len(fields)==3:
            names[fields[2]].append(int(fields[0],16))
    for sym in item['symbols']:
        need(names[sym['fn']]==[sym['va']],'symbol table')
        lo,=[off+sym['va']-va for off,va,size in capture.elf_offsets(f) if va<=sym['va']<va+size]
        need(lo==sym['offset'],'ELF code segment')
        if 'special' in sym:
            need(names['SharpYuvGetCPUInfo']==[sym['va']+sym['special']],'init sentinel')

def build(e,arch):
    d=e/arch
    b=read(d/'build.json')
    sel=read(d/'parent-d1-frozen-selection.json')
    need(sha((d/'sdk.tar.gz').read_bytes())==sel['archive'] and b['A']['sharp']['sha256']==sel['original']
         and b['B']['sharp']['sha256']==sel['candidate'],'original bundle')
    need(sha((d/'parent-seal.json').read_bytes())==b['parent']
         and sha((d/'parent-d1-seal.json').read_bytes())==b['d1'],'parent seals')
    for name,item in b['shared'].items():
        elf(d,d/name,item,arch)
    for who in ('direct','webp'):
        compiled=read(d/(who+'-compile.json'))['argv']
        need('-DNDEBUG' in compiled and '-c' in compiled,'assertion configuration')
        needed=re.findall(r'Shared library: \[(.+?)\]',(d/(who+'.elf')).read_text())
        need(('libwebp.so.7' in needed)==(who=='webp')
             and ('libsharpyuv.so.0' in needed)==(who=='direct'),'external consumer dependencies')
    maps={}
    for provider in ('A','B'):
        elf(d,d/provider/SHARP,b[provider]['sharp'],arch)
        for who in ('direct','webp'):
            elf(d,d/provider/who,b[provider][who],arch)
            maps[provider+'-'+who]=static_sources(d,b,provider,who)
    return b,maps

def runtime(b,grade,stage,snap):
    need(snap['before']==snap['after'] and snap['start']<snap['stop'],'installation changed')
    tree=snap['before']
    root=ROOTS[grade]
    cwd=b['cwd']
    need('set sysroot '+root in snap['command'] and
         'set exec-wrapper /enter '+root+' '+cwd in snap['command'],'execution root')
    p='B' if stage=='B' else 'A'
    if grade!='S1':
        lib=cwd+'/dynamic/lib/'
        need(tree[lib+SHARP]['sha256']==b[p]['sharp']['sha256'] and
             tree[lib+'libsharpyuv.so.0']=={'link':SHARP} and
             tree[lib+'libsharpyuv.so']=={'link':'libsharpyuv.so.0'},'SharpYUV install')
        need([k for k,v in tree.items() if 'libsharpyuv.so' in k and 'sha256' in v]==[lib+SHARP],
             'provider coexistence')
        for key in (WEB,'cwebp'):
            obj=b['shared'][key]
            need(tree[obj['path']]['sha256']==obj['sha256'],'upstream deployment')
    if grade=='D2':
        need(all(k.startswith(('/lib','/usr/lib/',cwd+'/')) for k in tree)
             and not any(k.endswith(('.h','.a','.pc','.py')) for k in tree),'unclean D2')
    for who in ('direct','webp'):
        obj=b['shared' if grade!='S1' else p][who]
        need(tree[obj['path']]['sha256']==obj['sha256'],'program deployment')
    return tree

def source(t,b,arch,grade,provider,who,tree):
    files=t['maps']['files']
    static=grade=='S1'
    app=b[provider if static else 'shared'][who]
    path=app['path']
    need(t['exe']==path and t['argv'][0]==path and path in files,'wrong consumer')
    need(files[path]['sha256']==app['sha256'],'wrong executable')
    syms=app['symbols']
    if static:
        need(not any(Path(k).name.startswith(('libwebp.so','libsharpyuv.so')) for k in files),'shared mapping')
    else:
        sharp=b[provider]['sharp']
        need(files.get(sharp['path'],{}).get('sha256')==sharp['sha256'],'wrong SharpYUV')
        syms=sharp['symbols']
        web=b['shared'][WEB]
        if who=='direct':
            need(web['path'] not in files,'direct linked WebP')
        else:
            need(files.get(web['path'],{}).get('sha256')==web['sha256'],'missing WebP mapping')
            syms=syms+web['symbols']
    root=ROOTS[grade]
    env=['COLUMNS=80','LC_ALL=C','LINES=24','PATH=/usr/bin:/bin','PWD='+b['cwd'],'SHELL=/bin/sh']
    if arch=='aarch64':
        env.append('SHLVL=1')
    need(t['external']['root']==root and t['external']['exe']==root+path
         and t['external']['cwd']==root+b['cwd'] and t['cwd']==b['cwd'] and t['env']==env,
         'root, cwd or environment')
    need(t['exit']==0 and t['pid']>0 and t['ticks']>0 and t['abi']==arch+'-linux-gnu','execution status')
    external=t['maps']['external']
    need(external.replace(' '+root+'/',' /')==t['maps']['raw'],'external mappings')
    code={}
    for line in t['maps']['raw'].splitlines():
        parts=line.split(None,5)
        if len(parts)<6 or not parts[-1].startswith('/'):
            continue
        region,flags,offset,dev,inode,name=parts
        need(name in tree and name in files,'unmapped runtime file')
        item=files[name]
        need(item['path']==name and item['inode']==int(inode) and item['dev']==[int(v,16) for v in dev.split(':')]
             and {k:item[k] for k in ['dev','inode','sha256']}==tree[name],'mapping file identity')
        code.setdefault(name,[])
        if 'x' in flags:
            code[name].append([*(int(v,16) for v in region.split('-')),int(offset,16)])
    need(code=={k:v['code'] for k,v in files.items()},'executable mapping')
    return syms


def parents(e,arch,b):
    d=e/arch
    root=e/'parents'/arch
    m=read(root/'manifest.json')
    d1=read(root/'d1.json')
    need(sha((root/'manifest.json').read_bytes())==read(d/'parent-seal.json')['sha256']
         and sha((root/'d1.json').read_bytes())==read(d/'parent-d1-seal.json')['sha256']
         and m['d1']['seal.json'][1]==b['d1'],'M1 manifest chain')
    files={'libwebp.a':'static/lib/libwebp.a',WEB:'dynamic/lib/'+WEB,'cwebp':'dynamic/bin/cwebp',
           'A/'+SHARP:'dynamic/lib/'+SHARP,'A/libsharpyuv.a':'static/lib/libsharpyuv.a',
           'B/'+SHARP:'candidate/sdk/lib/'+SHARP,'B/libsharpyuv.a':'candidate/sdk/lib/libsharpyuv.a',
           'sdk.tar.gz':'candidate/sdk.tar.gz','F0-shared':'upstream/client',
           'parent-d1-frozen-selection.json':'frozen/selection.json',
           'parent-d1-candidate-build.json':'candidate/build.json',
           'parent-d1-candidate-package.json':'candidate/package.json',
           'parent-d1-upstream-source.json':'upstream/source.json',
           'parent-d1-upstream-build.log':'upstream/build.log'}
    if arch=='x86_64':
        files['../decoder.so']='dynamic/lib/libwebpdecoder.so.3.2.0'
    for tier in ['static','dynamic']:
        files['../parents/'+arch+'/'+tier+'-CMakeCache.txt']='upstream/'+tier+'/CMakeCache.txt'
    sdk=d1['candidate']['sdk.tar.gz'][1]
    if (e/'p1-manifest.json').is_file():
        import p1_inputs
        sdk=p1_inputs.verify(d,read(d/'parent-d1-frozen-selection.json'),read(d/'parent-d1-candidate-build.json'))
        files={k:v for k,v in files.items() if not v.startswith(('candidate/','frozen/'))}
    for key,relative in files.items():
        group,sub=relative.split('/',1)
        path=d/key
        need(d1[group][sub]==m['d1'][relative]==[path.stat().st_size,sha(path.read_bytes())],
             'M1 parent mismatch '+key)
    for key,digest in b['headers'].items():
        need(sha((root/key).read_bytes())==digest==d1['dynamic'][key][1],'header identity')
    for name,src in [('F0-static','client'),('F0-link.map','link.map'),('F0-binding.json','binding.json')]:
        need(sha((d/name).read_bytes())==m['links']['A/client/'+src][1],'M1 static calibrator')
    need(sha((e/'parents/cpu.h').read_bytes())==b['cpu_header']
         ==read(d/'parent-d1-upstream-source.json')['src/dsp/cpu.h'][1],'CPU header')
    return dict(archive=b['parent'],dynamic=b['d1'],sdk=sdk,
                libwebp=b['webp_archive'],shared=b['shared'][WEB]['sha256'],
                cwebp=b['shared']['cwebp']['sha256'],build_id=read(d/'parent-d1-frozen-selection.json')['build_id'])


def installation(e,arch,grade,b,stage,tree):
    previous=read(e/'parents'/arch/'runtime.json')[stage]
    cwd=b['cwd']
    for key,record in previous.items():
        if grade=='S1' and key.startswith(cwd+'/dynamic/'):
            continue
        field='link' if 'link' in record else 'sha256'
        need(key in tree and tree[key][field]==record[field],'runtime drift '+key)
    if grade=='D2':
        new={k for k in tree if k not in previous}
        need(new=={cwd+'/external/direct',cwd+'/external/webp'} |
             {k for k in tree if k.startswith(cwd+'/inputs/')},'additional D2 files')

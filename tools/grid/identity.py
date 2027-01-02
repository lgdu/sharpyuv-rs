# SPDX-License-Identifier: BSD-3-Clause
"""Rebind the frozen M1 providers to real link inputs and to each process."""
from pathlib import Path
import re
import tarfile
import hashlib
import capture
import s_link
from spec import LIB, ARCHIVE, CLIENTS, ROOTS, digest, read, need, schedule


def file_id(f):
    return [f.stat().st_size,digest(f)]


def origin(d,b):
    parents = d/'parents'
    static = read(parents/'manifest.json')
    m = read(parents/'d1-manifest.json')
    selected = read(parents/'d1-frozen-selection.json')
    build = read(parents/'d1-candidate-build.json')
    need(b['parent']==digest(parents/'seal.json') and b['d1']==digest(parents/'d1-seal.json')
         and digest(parents/'manifest.json')==read(parents/'seal.json')['sha256']
         and digest(parents/'d1-manifest.json')==read(parents/'d1-seal.json')['sha256']
         and static['d1']['seal.json']==file_id(parents/'d1-seal.json')
         and static['d1']['manifest.json']==file_id(parents/'d1-manifest.json'),'M1 seal chain')
    p1=(d.parent/'p1-manifest.json').is_file()
    if p1:
        import p1_inputs
        p1_inputs.verify(d,selected,build)
    metadata=() if p1 else ('frozen/selection.json','candidate/build.json')
    for name in (*metadata,'upstream/build.log','upstream/source.json',
                 'upstream/dynamic/CMakeCache.txt','upstream/static/CMakeCache.txt'):
        need(static['d1'][name]==file_id(parents/('d1-'+name.replace('/','-'))),'M1 record '+name)
    for name in ('sharpyuv.h','sharpyuv_csp.h'):
        need(file_id(d/'include/sharpyuv'/name)==m['dynamic']['include/webp/sharpyuv/'+name],
             'upstream headers')
    for name in (LIB,ARCHIVE):
        need(file_id(d/'A'/name)==m['upstream'][name]==m['dynamic' if name==LIB else 'static']['lib/'+name],
             'A original')
    need(selected['original']==b['A']['sharp']['sha256'] and selected['candidate']==b['B']['sharp']['sha256']
         and selected['archive']==b['sdk'] and (p1 or file_id(d/'sdk.tar.gz')==m['candidate']['sdk.tar.gz'])
         and selected['build_id']==build['build_id'] and build['target']==d.name+'-unknown-linux-gnu',
         'M1 selection')
    with tarfile.open(d/'sdk.tar.gz','r:gz') as package:
        for name,raw in ((LIB,'libsharpyuv_c.so'),(ARCHIVE,'libsharpyuv_c.a')):
            sdk = 'sdk/lib/'+name
            need((p1 or file_id(d/'B'/name)==m['candidate'][sdk]==m['candidate']['raw/'+raw])
                 and digest(d/'B'/name)==build['raw'][raw]==build['artifacts'][raw]['sha256']
                 ==hashlib.file_digest(package.extractfile(sdk),'sha256').hexdigest(),'B provenance '+name)
    for name in ('4x2.rgba','client'):
        need(file_id(d/name)==m['upstream'][name],'calibration identity')
    for p in ('A','B'):
        if p1:
            p1_inputs.calibrator(d,p,s_link.selected)
            continue
        for name in ('binding.json','link.map','client'):
            need(file_id(d/p/name)==static['links'][p+'/client/'+name],'F0 static')
    return dict(m1=b['parent'],d1=b['d1'],sdk=b['sdk'],commit=build['commit'],tree=build['tree'],
                source=digest(parents/'d1-upstream-source.json'),target=build['target'])


def command(f,args):
    v = read(f)
    need(v['argv']==args and v['env']==dict(PATH='/usr/bin:/bin',LC_ALL='C') and
         v['start']<v['end'] and v['status']==0,'build command '+f.name)


def symbols(file,obj,provider):
    arch = file.parent.parent.name if provider else file.parent.name
    need(digest(file)==obj['sha256'] and capture.machine(file)==arch,'ELF identity '+file.name)
    raw = Path(str(file)+'.nm').read_text()
    actual = capture.parse_symbols(file,raw,False) if provider else []
    for v in actual:
        v['path']=obj['path']
    need(actual==obj['symbols'],'symbol/offset binding')
    elf = Path(str(file)+'.elf').read_text()
    need('libwebp' not in elf and ('[libsharpyuv.so.0]' in elf)==(file.name==LIB or not provider),
         'direct client dependencies')


def verify_build(d,b):
    proof = origin(d,b)
    proof['objects'] = b['objects']
    proof['links'] = {}
    ranges = {}
    cc = b['cc']
    libdir = b['cwd']+'/dynamic/lib'
    for grade in ROOTS:
        need(schedule(grade,b)==read(d/(grade+'.json')),'schedule')
    for who in (*CLIENTS,'client'):
        symbols(d/who,b['shared'][who],False)
        if who=='client':
            continue
        need(digest(d/(who+'.o'))==b['objects'][who],'object digest')
        command(d/(who+'-compile.json'),[cc,'-std=c11','-O2','-Wall','-Wextra','-Werror',
                '-DNDEBUG' if who=='ndebug' else '-UNDEBUG','-Iinclude','-c','../tools/c_client.c','-o',who+'.o'])
        command(d/(who+'-dynamic.json'),[cc,who+'.o','-LA','-Wl,-rpath,'+libdir,'-lsharpyuv','-o',who])
    for p in ('A','B'):
        dest = d/p
        symbols(dest/LIB,b[p]['sharp'],True)
        need(b[p]['archive']==digest(dest/ARCHIVE),'archive')
        for who in ('client',*CLIENTS):
            obj = b[p][who]
            symbols(dest/who,obj,True)
            if who=='client':
                linkmap = dest/'link.map'
                spec = read(dest/'binding.json')
                need(spec['exe']['sha256']==obj['sha256'] and spec['map']==digest(linkmap)
                     and spec['inputs'][ARCHIVE]==b[p]['archive'],'calibration link')
                members = spec['selected']
            else:
                linkmap = dest/(who+'.map')
                command(dest/(who+'-link.json'),[cc,who+'.o',ARCHIVE,'-lm',
                        '-Wl,-Map='+who+'.map,--cref,-t,-t','-o','application'])
                need(read(dest/(who+'-inputs.json'))=={who+'.o':b['objects'][who],ARCHIVE:b[p]['archive']},
                     'S1 inputs')
                trace = (dest/(who+'-link.stdout')).read_text()
                members = s_link.selected(linkmap.read_text(),trace)
                need(trace.splitlines().count(who+'.o')==trace.splitlines().count(ARCHIVE)==1,'S1 link trace')
            s_link.sources('client',members)
            sections = s_link.sections(linkmap.read_text())
            owners = {s['fn']:s_link.owner(sections,s['va']) for s in obj['symbols']}
            need(set(owners.values())<=set(members),'selected member provenance')
            proof['links'][p+'/'+who] = dict(exe=obj['sha256'],map=digest(linkmap),
                    archive=b[p]['archive'],members=members,owners=owners)
            ranges[p,who] = sections
    return proof,ranges


def installation(d,b,p,grade):
    cwd = b['cwd']
    files = read(d/'parents/runtime.json')[p]
    if grade=='S1':
        files = {k:v for k,v in files.items() if not k.startswith(cwd+'/dynamic/')}
        files[cwd+'/upstream/client']=dict(sha256=b[p]['client']['sha256'])
    elif grade=='D1':
        installed = read(d/'parents/d1-manifest.json')['dynamic']
        for name,(_,sha) in installed.items():
            key = cwd+'/dynamic/'+name
            if key not in files:
                files[key]=dict(sha256=sha)
        for n,t in [('libwebpdecoder.so','libwebpdecoder.so.3'),('libwebpdecoder.so.3','libwebpdecoder.so.3.2.0')]:
            files[cwd+'/dynamic/lib/'+n]=dict(link=t)
    for who in CLIENTS:
        files[cwd+'/external/'+who] = dict(sha256=b[p if grade=='S1' else 'shared'][who]['sha256'])
    return {k:v.get('sha256',v.get('link')) for k,v in files.items()}


def bound(actual,expected):
    need(actual==expected,'wrong provider or stale binding')


def process(folder,job,record,grade,b,expected,env):
    proc = record['process']
    root = ROOTS[grade]
    tree = read(folder/'tree.json')
    inventory = tree['before']
    need(inventory==tree['after'] and {k:v.get('sha256',v.get('link')) for k,v in inventory.items()}==expected,
         'installation drift')
    need(proc['argv']==job['argv'] and proc['cwd']==root+b['cwd'] and proc['exe']==root+job['argv'][0]
         and proc['env']==env and proc['root']==root and proc['ticks']>0,'consumer/process')
    actual = {}
    for line in proc['maps'].splitlines():
        fields = line.split(None,5)
        if len(fields)==6 and fields[5].startswith('/'):
            name = fields[5].removeprefix(root)
            f = inventory[name]
            need(fields[5].startswith(root+'/') and f['dev']==[int(v,16) for v in fields[3].split(':')]
                 and f['inode']==int(fields[4]),'device/inode')
            actual[name] = f
    need(actual==proc['files'] and actual[job['argv'][0]]['sha256']==job['exe']
         and not any('libwebp' in n for n in actual),'direct mappings')
    obj = b[job['provider']][job['who'] if grade=='S1' else 'sharp']
    bound(record['binding'],actual[obj['path']])
    bound(record['binding']['sha256'],obj['sha256'])
    need([k for k in actual if 'libsharpyuv' in k]==([] if grade=='S1' else [obj['path']]),'direct provider')
    return obj,inventory

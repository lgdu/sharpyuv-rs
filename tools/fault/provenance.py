# SPDX-License-Identifier: BSD-3-Clause
"""Independently resolve M1 packages, allocation sites and per-process locations."""
from pathlib import Path
import tarfile
import hashlib
import events
import identity
from events import capture, s_link, cal
from spec import WEB, WEB_API, SHARP, need, read, digest, bindings


def offset(f,s):
    va=s['va']
    wanted, = [o+va-v for o,v,n in capture.elf_offsets(f) if v<=va<v+n]
    need(wanted==s['offset'],'allocator offset')


def workspace(f,site,a):
    # Pinned P1 compiler outputs. Decode the actual call, since there are multiple
    # finish_grow instantiations with identical names in both final link types.
    code=f.read_bytes()
    if a=='aarch64':
        i=site['offset']+0x160
        insn=int.from_bytes(code[i:i+4],'little')
        need(insn>>26==0x25,'workspace BL')
        return site['va']+0x160+(((insn&0x3ffffff)^0x2000000)-0x2000000)*4
    i=site['offset']+0x1d3
    need(code[i]==0xe8,'workspace CALL')
    return site['va']+0x1d8+int.from_bytes(code[i+1:i+5],'little',signed=True)


def verify(e,a):
    d=e/a
    b,links=identity.build(e,a)
    proof=identity.parents(e,a,b)
    parents=e/'parents'/a
    old=read(parents/'manifest.json')
    original=read(parents/'d1.json')
    candidate=read(d/'parent-d1-candidate-build.json')
    p1=(e/'p1-manifest.json').exists()
    if p1:
        import p1_inputs
        need(digest(d/'engine.rs')==candidate['files']['src/engine.rs'],'workspace source')
    source=read(d/'parent-d1-upstream-source.json')
    need(digest(d/'lib.rs')==candidate['files']['capi/src/lib.rs'] and
         b['arch']==a and candidate['target']==a+'-unknown-linux-gnu','Rust revision')
    for f in (e/'sources').rglob('*'):
        if f.is_file():
            need(digest(f)==source[str(f.relative_to(e/'sources'))][1],'upstream evidence')
    for image in ['4x2.rgba','5x5.rgba']:
        need(digest(d/image)==original['upstream'][image][1],'image identity')
    with tarfile.open(d/'sdk.tar.gz','r:gz') as package:
        for name,raw in ((SHARP,'libsharpyuv_c.so'),('libsharpyuv.a','libsharpyuv_c.a')):
            need(digest(d/'B'/name)==candidate['raw'][raw]==candidate['artifacts'][raw]['sha256']
                 ==hashlib.file_digest(package.extractfile('sdk/lib/'+name),'sha256').hexdigest(),
                 'Rust raw output to package')
    need(digest(d/'client')==digest(d/'F0-shared'),'dynamic calibrator')
    for p in ('A','B'):
        if p1:
            p1_inputs.calibrator(d,p,s_link.selected)
        for key in (() if p1 else ('link.map','binding.json','client')):
            need(digest(d/p/key)==old['links'][p+'/client/'+key][1],'M1 calibration inputs')
        binding=read(d/p/'binding.json')
        need(binding['inputs']['libsharpyuv.a']==b[p]['archive'] and
             binding['map']==digest(d/p/'link.map') and binding['exe']['sha256']==digest(d/p/'client'),
             'M1 calibration map')
        for item in (b[p]['webp'],b['shared'][WEB]):
            need({s['fn'] for s in item['symbols'] if s['fn'].startswith('WebP')}==set(WEB_API),
                 'WebP coverage')
    for who in ('direct','webp','sharp'):
        item=b['B'][who]
        f=d/'B'/(SHARP if who=='sharp' else who)
        nm=Path(str(f)+'.nm').read_text().splitlines()
        if p1:
            need([x['fn'] for x in item['rust']]==['pipeline','__rust_alloc','__rdl_alloc','grow'],
                 'workspace sites')
        for s in item['rust']:
            key=s['fn']
            label='sharpyuv_c::buffer' if key.startswith('buffer') else key
            if p1:
                label={'pipeline':'sharpyuv::engine::Pipeline::new',
                       'grow':'alloc::raw_vec::finish_grow'}.get(key,key)
            vals=[int(line.split()[0],16) for line in nm if line.split()[2:]==[label]]
            if key=='grow':
                target=workspace(f,item['rust'][0],a)
                need(target in vals,'workspace target')
                vals=[target]
            need(s['path']==item['path'] and s['va']==vals[int(key[-1]) if key.startswith('buffer') else 0],
                 'Rust allocator address')
            offset(f,s)
            if who!='sharp':
                owner=s_link.owner(events.spans(d/'B'/(who+'.map')),s['va'])
                need(owner in links['B-'+who]['members'] and owner.startswith('libsharpyuv.a('),
                     'Rust allocator archive')
    malloc=b['malloc']
    libc=d/'libc.so.6'
    need(read(parents/'runtime.json')['A'][malloc['path']]['sha256']==digest(libc) and
         [int(line.split()[0],16) for line in (d/'libc.nm').read_text().splitlines()
          if ' malloc@@' in line]==[malloc['va']],'libc origin')
    offset(libc,malloc)
    proof.update(commit=candidate['commit'],source=digest(d/'lib.rs'),tree=candidate['tree'],
                 links=links,malloc=malloc,libc=digest(libc))
    return b,proof


def tree(e,a,g,b,stage,snap):
    installed=identity.runtime(b,g,stage,snap)
    p='B' if stage=='B' else 'A'
    expected=read(e/'parents'/a/'runtime.json')[p]
    cwd=b['cwd']
    if g=='S1':
        expected={k:v for k,v in expected.items() if not k.startswith(cwd+'/dynamic/')}
        expected[cwd+'/upstream/client']=dict(sha256=b[p]['client']['sha256'])
    if g=='D1':
        for k,(_,sha) in read(e/'parents'/a/'d1.json')['dynamic'].items():
            expected.setdefault(cwd+'/dynamic/'+k,dict(sha256=sha))
        for fn,dest in [('libwebpdecoder.so','libwebpdecoder.so.3'),('libwebpdecoder.so.3','libwebpdecoder.so.3.2.0')]:
            expected[cwd+'/dynamic/lib/'+fn]=dict(link=dest)
    for who in ('direct','webp'):
        expected[cwd+'/external/'+who]=dict(sha256=b[p if g=='S1' else 'shared'][who]['sha256'])
    expected[cwd+'/inputs/trio.rgba']=dict(sha256=digest(e/'trio.rgba'))
    need(set(installed)==set(expected),'runtime file set')
    for k,r in expected.items():
        field='link' if 'link' in r else 'sha256'
        need(installed[k].get(field)==r[field],'installed identity '+k)
    return installed


def process(d,g,b,j,t,installed):
    p,who=j['provider'],j['who']
    # The independent calibrator is also a direct SharpYUV consumer.
    app=b
    if who=='client':
        app=dict(b)
        for key in (p,'shared'):
            app[key]=dict(b[key],direct=b[key]['client'])
    syms=identity.source(t,app,d.name,g,p,'direct' if who=='client' else who,installed)
    want,aux=bindings(b,g,j)
    need(syms==want and t['argv']==j['argv'] and t['id']==j['id']
         and t['maps']['files'][t['exe']]['sha256']==j['exe'],'launch association')
    link=d/p/('link.map' if who=='client' else who+'.map') if g=='S1' else None
    pairs,ev=events.pair(t,syms,j['phase'],link,'residue' if j['mode']=='one' else '')
    if j['phase']=='F2':
        need(not t['allocations'] and not t['treatments'],'F2 injection')
        return {},[],None,{}
    def resolve(s):
        codes=t['maps']['files'][s['path']]['code']
        pc,=[lo+s['offset']-off for lo,hi,off in codes if off<=s['offset']<off+hi-lo]
        return pc
    if link:
        bias,={resolve(s)-s['va'] for s in syms}
    def caller(pc):
        if link:
            return s_link.owner(events.spans(link),pc-1-bias)
        name,=[name for name,info in t['maps']['files'].items()
               if any(lo<=pc-1<hi for lo,hi,_ in info['code'])]
        return Path(name).name
    return pairs,ev,caller,{s['fn']:resolve(s) for s in aux}


def calibrate(f,j,t,ev,arm,avx2=True):
    args=(j['mode'],(f/'stdout').read_bytes(),(f/'files/planes').read_bytes(),ev,arm)
    gate=cal.validate(*args)
    gate['controls']=cal.negatives(*args)
    need(gate==read(f/'gate.json') and not t['treatments'] and not t['allocations'],'F0 gate')
    if j['mode']=='policy':
        if j['provider']=='A':
            need('false-restore' in gate['controls'],'preserve marker control')
        seq=[v for v in ev if v['kind']=='enter' and v['fn'] in (cal.CONVERT,cal.OPTIONS)
             and not v['caller'].startswith('libsharpyuv')]
        seen=[]
        for v,policy in zip(seq,cal.policies('policy',arm),strict=True):
            end=next(x['ns'] for x in ev if x['kind']=='return' and x['fn']==v['fn'] and x['ns']>v['ns'])
            kernels={capture.KERNELS[x['fn']] for x in ev if x['kind']=='kernel' and v['ns']<x['ns']<end}
            chosen=capture.expected_kernel(arm,j['provider']=='B',policy,avx2)
            need(kernels=={chosen},'calibration dispatch')
            seen.append([policy,chosen])
        gate['dispatch']=seen
    return gate

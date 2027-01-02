# SPDX-License-Identifier: BSD-3-Clause
"""Recheck the unchanged M2 C-client binaries and the two Rust references."""
import csv
import hashlib
from pathlib import Path
import re
import zlib
from measure import digest, need, read
from ledger import ARCHES, failed_control
from gridcheck import LOCK, MODES
import c_grid
import s_link


def grid_run(e, arch, provider, kind, mode, blobs):
    root = e/'grid'
    d = root/arch
    dest = d/'results'/provider/kind/mode
    exe = (d/provider if kind=='static' else d)/mode
    rows,data = {},{}
    nd = int(mode=='ndebug')
    actions = ['full','skip','reject']
    need({f.name for f in dest.iterdir()}=={a+s for a in actions for s in ('.json','.csv','.stderr')},'grid set')
    for action in actions:
        meta = read(dest/(action+'.json'))
        n = -2 if action=='full' else -3
        run = Path(meta['argv'][n])
        need(meta['status']==int(action=='reject') and digest(exe)==meta['exe']
             and read(root/'freeze.json')['time'] < meta['start'] < meta['end']
             and run.parts[-len(exe.relative_to(e).parts):]==exe.relative_to(e).parts
             and Path(meta['argv'][n+1]).name==action+'.csv'
             and (action=='full' or meta['argv'][-1]=='--'+action),'grid process')
        stderr = (dest/(action+'.stderr')).read_text()
        if kind=='dynamic':
            sharp = run.parents[2]/arch/('A' if provider=='A' else 'P1')/'libsharpyuv.so.0'
            if action=='full':
                for fn in c_grid.EXPECTED:
                    matches = [s for s in stderr.splitlines() if 'binding file '+str(run)+' ' in s
                               and s.endswith(chr(96)+fn+"'")]
                    need(len(matches)==1 and ' to '+str(sharp)+' [0]' in matches[0],'grid provider')
        else:
            need('libsharpyuv.so' not in stderr,'unexpected dynamic provider')
        records = list(csv.reader((dest/(action+'.csv')).read_text().splitlines()))
        need(records.pop(0)==['ndebug',str(nd)],'assertion configuration')
        rows[action] = records
        key,size = meta['output']
        need(blobs[key]==size,'output size')
        data[action] = zlib.decompress((e/'blobs'/key).read_bytes())
    calls,stream = rows['full'],data['full']
    counts = c_grid.verify(calls,stream)
    need(len(rows['skip'])==1152 and len(data['skip'])==len(stream) and len(rows['reject'])==2
         and rows['reject'][-1][-2:]==['return','0'] and len(data['reject'])==c_grid.PRESETS,'negative controls')
    negatives = [failed_control(c_grid.verify,msg,events,output) for msg,events,output in [
        ('missing call at 1',rows['skip'],data['skip']),
        ('wrong request key at 2',calls[:3]+calls[:3]+calls[6:],stream),
        ('conversion failed at 1',rows['reject']+calls[2:],stream),
        ('short output at 1152',calls,stream[:-1])]]
    return dict(exe=digest(exe),counts=counts,output=read(dest/'full.json')['output'],controls=negatives)


def grid(e, blobs):
    base = e/'grid'
    need(digest(base/'parent.json')==LOCK,'M2 grid manifest')
    parent = read(base/'parent.json')
    need(parent['tools/c_grid.py'][1]==digest(base/'tools/c_grid.py'),'frozen counter')
    result = {}
    for arch in ARCHES:
        d = base/arch
        reference = None
        for mode in MODES:
            for suffix in ('','.o','-compile.json','-dynamic.json'):
                need(digest(d/(mode+suffix))==parent[arch+'/'+mode+suffix][1],'M2 client or object')
            flags = read(d/(mode+'-compile.json'))['argv']
            need([f for f in flags if f.endswith('NDEBUG')]==['-DNDEBUG' if mode=='ndebug' else '-UNDEBUG'],
                 'compile flags')
            link = mode+'-link.json'
            need(digest(d/'A'/link)==parent[arch+'/A/'+link][1] and
                 digest(d/'A'/mode)==parent[arch+'/A/'+mode][1],'M2 reference')
            original = read(d/'A'/link)
            for p in ('A','B'):
                relink = read(d/p/(mode+'-relink.json'))
                need(relink['argv']==original['argv'] and relink['env']==original['env']
                     and relink['status']==0 and relink['obj']==digest(d/(mode+'.o'))
                     and relink['compiler']==read(e/arch/'clients.json')['compiler']
                     and relink['archive']==digest(e/'smoke'/arch/p/'libsharpyuv.a'),'grid relink')
                text = (d/p/(mode+'.map')).read_text()
                chosen = s_link.selected(text,relink['stdout'])
                s_link.sources('direct',chosen)
                need(all(re.search(r'^\s+0x[\da-f]+\s+'+fn+'$',text,re.M) for fn in c_grid.EXPECTED),
                     'grid mapping')
                for kind in ('dynamic','static'):
                    key = '/'.join([arch,'results',p,kind,mode])
                    r = grid_run(e,arch,p,kind,mode,blobs)
                    if kind=='static':
                        r.update(archive=relink['archive'],members=chosen)
                    if reference is None:
                        reference = r['output']
                    need(reference==r['output'],'grid changed within target')
                    result[key] = r
    need(len(list(base.glob('*/results/*/*/*/full.json')))==len(result)==16,'grid coverage')
    return result


def cli(e):
    base = e/'cli'
    frozen = read(base/'freeze.json')
    cases = ['sharp','off','noasm','small','version']
    need(frozen['cases']==cases and frozen['tool']==digest(e/'review/cli.py'),'CLI plan')
    result = {}
    for arch,cpu in [('x86_64','native'),('x86_64','Nehalem'),('aarch64','cortex-a72')]:
        ref = {}
        d = base/arch
        need(digest(d/'cwebp')==read(e/'report.json')['origins'][arch]['cwebp'],'cwebp')
        for stage in ('A','P1','restore'):
            lib = 'P1' if stage=='P1' else 'A'
            sub = d/cpu/stage
            for case in cases:
                key = str((sub/case).relative_to(base))
                j = read(sub/(case+'.json'))
                path = sub/(case+'.raw')
                raw = path.read_bytes()
                need(j['status']==0 and frozen['time']<j['start']<j['end'] and digest(path)==j['output']
                     and j['provider']==digest(e/arch/lib/'libsharpyuv.so.0'),'CLI execution')
                argv = j['argv']
                idx, = [i for i,arg in enumerate(argv) if arg.endswith('/cwebp')]
                exe = Path(argv[idx])
                if cpu!='native':
                    need(argv[0] in frozen['qemu'] and argv[1:3]==['-cpu',cpu],'CLI CPU')
                logs = (sub/(case+'.log')).read_text()
                for image in [exe.parents[2]/arch/lib/'libsharpyuv.so.0',exe.parents[2]/arch/'libwebp.so.7',
                              exe.parent/'libwebpdemux.so.2']:
                    need(logs.count('calling init: '+str(image)+'\n')==1,'CLI image '+str(image))
                if case=='version':
                    need(argv[idx+1:]==['-version'] and raw.splitlines()==[b'1.6.0',b'libsharpyuv: 0.4.2'],'version')
                else:
                    png = '4x2.png' if case=='small' else '5x5.png'
                    opts = [] if case=='off' else ['-sharp_yuv']
                    if case=='noasm':
                        opts.append('-noasm')
                    need(argv[idx+1:]==['-quiet','-q','75','-m','4',*opts,str(exe.parent/png),'-o','-']
                         and raw[:4]==b'RIFF' and len(raw)==int.from_bytes(raw[4:8],'little')+8,'cwebp output')
                need(ref.setdefault(case,raw)==raw,'CLI byte mismatch')
                result[key]=j['output']
    need(len(list(base.glob('*/*/*/*.json')))==len(result)==45,'cwebp coverage')
    return result


def regression(e,src):
    d = e/'regression'
    log = (d/'log').read_text()
    need(log.startswith('rustc 1.85.0 ') and 'FAILED' not in log and 'Verified both differential suites' in log
         and log.count('pixel_reader_replays_entire_bands_and_uses_absolute_windows ... ok')>=3
         and log.count('argb_visible_samples_only_and_disjoint_output_rows ... ok')>=3,'toolchain or tests')
    expected = list(csv.DictReader((d/'boundaries.csv').read_text().splitlines()))
    result = {}
    for arch in ARCHES:
        for wide in (True,False):
            name = 'oracle-wide' if wide else 'oracle'
            exe = d/name if arch=='x86_64' else d/'arm'/('plain' if wide else '')/'oracle-arm'
            for k in (['wide','wide-stress','wide-edges'] if wide else ['verify','stress','edges']):
                f = d/arch/(k+'.csv')
                rows = list(csv.DictReader(f.read_text().splitlines()))
                need(log.count(' '+digest(exe)+' '+k+' OK\n')==1,'diagnostic binary')
                if k.endswith('edges'):
                    need(len(rows)==240 and rows==[r for r in expected if r['reference']==name],'sRGB')
                else:
                    need(f.read_bytes()==src['docs/results/'+arch+'/'+f.name],'Rust differential')
                result[arch+'/'+k]=dict(records=len(rows),sha256=digest(f),oracle=digest(exe))
    return result



def require_observation(claim, intervals):
    need(intervals is not None and len(intervals)==claim,'missing formal sweep boundaries')


def bands(e):
    """Report only diagnostic passes. No inference from an SDK return or output."""
    root = e/'bands'
    lock = read(root/'freeze.json')
    need(lock['cases']==list(range(3,17)) and digest(root/'bands.py')==digest(e/'review/bands.py')
         and lock['version'].startswith('rustc 1.85.0 '),'diagnostic plan')
    cases = {}
    for arch,backend in [('x86_64','Avx2'),('aarch64','Neon')]:
        d = root/(arch+'-stats')
        build = lock['builds'][arch]
        rlib = e/'regression'/('arm' if arch=='aarch64' else '')/'libsharpyuv.rlib'
        need(build['status']==0 and build['lib']==digest(rlib)
             and digest(rlib) in (e/'regression/log').read_text()
             and '--target='+arch+'-unknown-linux-gnu' in build['argv'],'diagnostic archive')
        for i in range(3,17):
            key = f'{i:02}-direct'
            log = read(d/(key+'.json'))
            base = e/'height/P1' if arch=='aarch64' and i>=8 else e/arch/'P1/runs'
            sample = read(base/(key+'.json'))
            stats = (d/(key+'.stats')).read_text().split()
            rounds,passes,count = map(int,stats[1:])
            height = int(sample['argv'][-5])
            need(stats[0]==backend and log['argv'][-3:]==sample['argv'][-6:-3] and log['status']==0
                 and lock['time']<log['start']<log['end'] and log['input']==sample['input']
                 and passes==len(log['output']) and count==passes*((height+1)//2)
                 and [log['output'][-1],log['bytes']]==sample['output'][0],'band identity')
            if i<5:
                need((rounds,passes)==(3,3) and len(set(log['output']))==3,'forced rescan')
            if i>=8:
                need((rounds,passes)==(2,1),'uncontrolled memory comparison')
            for pos,sha in enumerate(log['output'][:-1]):
                data = zlib.decompress((d/f'{key}-{pos}.zlib').read_bytes())
                need(hashlib.sha256(data).hexdigest()==sha and len(data)==log['bytes'],'partial sweep')
            cases[arch+'/'+key] = dict(backend=backend,iterations=rounds,passes=passes,bands=count,
                                       sweeps=log['output'],input=log['input'],formal_passes=None)
    return dict(diagnostic=cases,rejected=failed_control(require_observation,
                'missing formal sweep boundaries',3,None))

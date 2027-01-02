# SPDX-License-Identifier: BSD-3-Clause
"""Reconcile complete allocation intervals against the layouts in the two source trees."""
from pathlib import Path
import struct
import zlib
from measure import digest, need, read

PROVIDERS = ('A','P0','P1')
ARCHES = ('x86_64','aarch64')


def roster(arch):
    # Independent of the collector, including the repeated widths and pads.
    tiny = [(5,5,9,1),(5,5,0,0),(5,5,0,1),(17,5,11,0),(35,13,7,1),
            (127,129,0,1),(257,259,13,0),(257,259,0,0)]
    result = [[*r,1,int(i==0)] for i,r in enumerate(tiny)]
    if arch=='x86_64':
        for w,h in [(8000,64),(8000,512),(8000,3000),(8000,6000),
                    (512,512),(1000,512),(2000,512),(4000,512)]:
            result.append([w,h,0,0,0,0])
        result.append([8000,512,19,0,0,0])
    return result


def executable(path):
    raw = path.read_bytes()
    need(raw[:6] == b'\x7fELF\x02\x01','ELF64 LE')
    start, = struct.unpack_from('<Q',raw,32)
    stride,count = struct.unpack_from('<HH',raw,54)
    segments = []
    for at in range(start,start+stride*count,stride):
        kind,flags,_,va,_,_,size,_ = struct.unpack_from('<IIQQQQQQ',raw,at)
        if kind == 1 and flags & 1:
            segments.append((va,va+size))
    (bounds,) = segments
    return bounds


def constants(d):
    names = ('kLinearToGammaTabS','kGammaToLinearTabS') if d.name=='A' else (
        'sharpyuv::engine::SRGB8','sharpyuv::gamma::FORWARD','sharpyuv::gamma::SEGMENTS',
        'sharpyuv::gamma::INVERSE10','sharpyuv::kernels::avx2::measure::Measure::run::FORWARD10')
    found = {}
    for line in (d/'symbols.txt').read_text().splitlines():
        parts = line.split(maxsplit=3)
        if len(parts)==4 and parts[3] in names:
            need(parts[2] in ('r','b') and parts[3] not in found,'table type')
            found[parts[3]] = int(parts[1],16)
    need(set(names[:-1]) <= found.keys() and len(found)>=2,'static lookup tables')
    return found


def pipeline(p, stages):
    return [n*p for n in [12,4,3,4,4,3,3,3]+[4,4,3,3]*stages]


def expected(name,w,h,failed,cache,alloc):
    # No allocation can be silently charged to the core. Each size and position
    # must agree, even if a stray temporary would not change the high-water mark.
    p = w + w%2
    area = p*(h+h%2)
    staging = 3*w*h if name=='P0' else 0
    if name=='A':
        sizes = [12*p,2*area,2*area,4*p,3*area//2,3*area//2,3*p]
        stages = None
        peak = sum(sizes) - (12*p if failed else 0)
    else:
        sizes = ([staging] if staging else []) + ([cache] if cache else [])
        preview = []
        stages = 0
        if failed:
            sizes.append(12*p)
            peak = 0
        else:
            if w*h>=1024:
                limit = 96 if w*h>=65536 else 32 if w*h>=16384 else 24 if w*h>=4096 else 16
                preview = pipeline(min(p,limit),4)
                sizes += preview
            stages, rem = divmod(len(alloc)-len(sizes)-8,4)
            need(not rem and stages in (2,3,4),'pipeline shape')
            main = pipeline(p,stages)
            sizes += main
            peak = max(sum(preview),sum(main))
    need(alloc == sizes,'allocation sequence')
    return staging,peak,stages


def reconcile(name,arch,phase,w,h,operations,bounds):
    cold_cache = 65536 if phase==1 and name!='A' and arch=='aarch64' else 0
    failed = phase==3
    sizes = []
    rejected = []
    live = {}
    peak = 0
    for op,pc,n,ptr in operations:
        need(bounds[0] <= pc < bounds[1], 'foreign allocation site')
        if op=='f':
            need(not n and ptr in live,'unknown free')
            del live[ptr]
        else:
            need(op in ('m','c') and n>0 and ptr not in live,'unknown allocator or duplicate')
            sizes.append(n)
            if not ptr:
                rejected.append((len(sizes),n))
            else:
                live[ptr]=n
                peak = max(peak,sum(live.values()))
    need(rejected == ([(2 if name=='P0' else 1,72)] if failed else []),'injection target')
    need(list(live.values()) == ([cold_cache] if cold_cache else []),'unfreed temporary')
    staging, core, stages = expected(name,w,h,failed,cold_cache,sizes)
    need(peak == staging+core+cold_cache,'lifetime peak')
    return dict(adapter=staging,core=core,temporary=peak-cold_cache,table_heap_added=cold_cache,
                allocated=sum(sizes)-sum(n for _,n in rejected),stages_allocated=stages,
                allocations=len(sizes)-len(rejected),failed=rejected)


def failed_control(fn, reason, *args):
    try:
        fn(*args)
    except ValueError as err:
        need(str(err)==reason,'unexpected negative '+str(err))
        return reason
    raise ValueError('missed negative '+reason)


def valid_success(actual,other):
    need(actual==other,'output bytes')


def inspect(e,a,d,key,case,bounds,cut,blobs,negatives):
    name, arch = d.name, a.name
    mode = key.split('-')[1]
    web = mode in ('encode','explicit')
    extra = arch=='aarch64' and int(key[:2])>=8
    folder = e/'height'/name if extra else d/'runs'
    j = read(folder/(key+'.json'))
    w,h,pad,alpha,pattern,fault = case
    base = Path(j['argv'][-7]).parent
    need(j['argv'][-7:]==[str(base/mode),*map(str,case)] and base.name==arch
         and j['provider']==digest(d/'libsharpyuv.so.0') and j['exe']==digest(a/mode)
         and j['status']==0 and cut[0]<j['start']<j['end']<cut[1],'run identity')
    libpath = str(base/name)+':'+str(base)
    if arch=='aarch64':
        need(j['argv'][1:7]==['-cpu','cortex-a72','-L','/workspace/arch/guest','-E','LD_LIBRARY_PATH='+libpath],
             'guest launcher')
    else:
        need(j['env']==dict(LC_ALL='C',LD_LIBRARY_PATH=libpath),'loader')
    need(len(j['output'])==1+fault and j['input'][1]==(4*w+pad)*h,'blob shape')
    for sha,length in [j['input'],*j['output']]:
        need(blobs[sha]==length,'blob length')
    if fault:
        valid_success(*j['output'])
    lines = [s.split() for s in (folder/(key+'.log')).read_text().splitlines()]
    image,pid,provider,lib,lo,hi = lines.pop(0)
    need(image=='image' and int(pid)>0 and provider==str(base/name/'libsharpyuv.so.0')
         and lib==(str(base/'libwebp.so.7') if web else '-') and (int(lo),int(hi))==bounds,'loaded image')
    ids = [1,2,3,4] if fault else [1,2]
    rows,planes = [],[]
    events = {k:[] for k in ids}
    prev = 0
    for kind,*args in lines:
        if kind=='event':
            phase,op,pc,n,ptr = args
            need(int(phase)>=prev,'event order')
            prev = int(phase)
            events[prev].append((op,int(pc),int(n),int(ptr)))
        else:
            need(not prev and kind in ('failed_plane','request'),'record kind')
            (rows if kind=='request' else planes).append(list(map(int,args)))
    sentinel = [43,0,43] if name=='P0' else [43,43,0]
    need(planes==([sentinel] if fault and not web else []),'failed output guard')
    need([r[0] for r in rows]==ids,'request order')
    if fault:
        sites = [op[1] for op in events[3] if op[0] in ('m','c') and not op[3]]
        reference = [[op[1] for op in events[i] if op[0] in ('m','c') and op[2]==72][0] for i in (2,4)]
        need(len(sites)==1 and reference==sites*2,'allocation site or recovery')
    records = []
    for phase,x,y,p,al,pat,ok,err,caller,length,before,peak,hit in rows:
        need([x,y,p,al,pat]==([256,66,0,0,0] if phase==1 else case[:5]),'frame')
        yuv = x*y+2*((x+1)//2)*((y+1)//2)
        need((ok,err,hit)==(int(phase!=3),int(web and phase==3),int(phase>=3))
             and caller==(4*x+p)*y+(4*x*y if web else yuv) and peak>=before>0,'caller status')
        if phase==3:
            need(length==0,'failed writer')
        elif mode!='encode':
            need(length==yuv+(x*y if al and web else 0),'plane sizes')
        else:
            need(length>12,'empty webp')
        if phase in (2,4):
            need(length==j['output'][phase//2-1][1],'recorded bytes')
        ops = events[phase]
        result = reconcile(name,arch,phase,x,y,ops,bounds)
        if phase==2 and name=='P1' and fault and mode=='direct':
            def reject(reason, edits):
                return failed_control(reconcile,reason,name,arch,phase,x,y,edits,bounds)
            missing = events[3].copy()
            missing[0] = (*missing[0][:3],123)
            negatives[arch]=[failed_control(reconcile,'injection target',name,arch,3,x,y,missing,bounds),
                             reject('unfreed temporary',ops[:-1]),
                             reject('allocation sequence',[(ops[0][0],ops[0][1],73,ops[0][3])]+ops[1:]),
                             reject('foreign allocation site',[('m',int(hi),72,ops[0][3])]+ops[1:])]
        records.append(dict(result,id=phase,caller=caller,returned=ok,error=err,output_bytes=length,
                            vmhwm_kib=peak if arch=='x86_64' else None,
                            before_kib=before if arch=='x86_64' else None))
    return dict(run=str(folder.relative_to(e)/key),arch=arch,provider_name=name,pid=int(pid),provider=j['provider'],input=j['input'],
                output=j['output'],requests=records,case=case,mode=mode)


def audit(e,blobs):
    start = read(e/'base.json')['time']
    end = read(e/'baseline.json')['end']
    later = read(e/'candidate.json')['time']
    need(start<end<later,'baseline precedes P1')
    frozen = read(e/'height/freeze.json')
    boundary = read(e/'height/reference.json')['time']
    need(frozen['cases']==roster('x86_64')[8:] and frozen['candidate']==digest(e/'candidate.json')
         and frozen['qemu']==read(e/'aarch64/clients.json')['qemu']
         and later<frozen['time']<boundary,'additional ARM series')
    results,tables,negatives = {},{},{}
    for arch in ARCHES:
        a = e/arch
        schedule = roster(arch)
        need(read(a/'clients.json')['cases']==schedule,'case roster')
        bounds = {}
        for name in PROVIDERS:
            d = a/name
            tables[arch+'/'+name] = constants(d)
            bounds[name] = executable(d/'libsharpyuv.so.0')
        ref = {}
        for i,case in enumerate(roster('x86_64')):
            for mode in (['direct','encode'] if i else ['direct','encode','options','explicit']):
                key = f'{i:02}-{mode}'
                cohort = []
                for name in PROVIDERS:
                    cut = (later,2**63) if name=='P1' else (start,end)
                    if arch=='aarch64' and i>=8:
                        cut = (boundary,2**63) if name=='P1' else (frozen['time'],boundary)
                    r = inspect(e,a,a/name,key,case,bounds[name],cut,blobs,negatives)
                    results[r['run']] = r
                    cohort.append(r)
                for r in cohort[1:]:
                    need(cohort[0]['input']==r['input'],'different input')
                    valid_success(cohort[0]['output'],r['output'])
                before,after = [r['requests'][1] for r in cohort[1:]]
                need(before['core']==after['core'] and before['temporary']-after['temporary']==3*case[0]*case[1],
                     'staging isolation')
                if i>=8:
                    need(after['stages_allocated']==2 and after['temporary']==64*case[0],'linear width bound')
                ref[key] = cohort[0]
                need(ref[key]['input']==ref[f'{i:02}-direct']['input'],'source pairing')
                if mode=='encode':
                    encoded = zlib.decompress((e/'blobs'/ref[key]['output'][0][0]).read_bytes())
                    need(encoded[:4]==b'RIFF' and encoded[8:12]==b'WEBP'
                         and len(encoded)==8+int.from_bytes(encoded[4:8],'little'),'RIFF size')
        for name in PROVIDERS:
            need({p.name for p in (a/name/'runs').iterdir()}==
                 {k+s for k in ref if int(k[:2])<len(schedule) for s in ('.log','.json')},'extra or missing run')
            if arch=='aarch64':
                need({p.name for p in (e/'height'/name).iterdir()}==
                     {k+s for k in ref if int(k[:2])>=8 for s in ('.log','.json')},'ARM run inventory')
        def content(key,field='output'):
            record = ref[key][field]
            return zlib.decompress((e/'blobs'/(record[0][0] if field=='output' else record[0])).read_bytes())
        for i,case in enumerate(roster('x86_64')):
            w,h,pad,alpha,pattern,_ = case
            if i>=8 and not pad:
                continue
            stride = 4*w+pad
            rgba = content(f'{i:02}-direct','input')
            for y in range(h):
                row = rgba[y*stride:(y+1)*stride]
                need(row[4*w:]==bytes([0xa5])*pad,'padding')
                opacity = row[3:4*w:4]
                need((min(opacity)<255 if alpha else min(opacity)==255),'alpha coverage')
        direct = content('00-direct')
        rgba = content('00-direct','input')
        valid_success(content('00-options'),direct)
        valid_success(content('00-explicit'),direct+b''.join(rgba[y*29+3:y*29+20:4] for y in range(5)))
        valid_success(content('01-direct'),direct)
        for i,j in [(0,2),(6,7),(9,16)]:
            for client in ('direct','encode'):
                valid_success(ref[f'{i:02}-{client}']['output'][0],ref[f'{j:02}-{client}']['output'][0])
        for pos in (0,25,34):
            changed = bytearray(direct)
            changed[pos] ^= 1
            negatives[arch].append(failed_control(valid_success,'output bytes',changed,direct))
        bitstream = bytearray(content('00-encode'))
        bitstream[-1] ^= 1
        negatives[arch].append(failed_control(valid_success,'output bytes',bitstream,content('00-encode')))
    need(len(results)==216,'missing sample')
    return dict(tables=tables,runs=results,controls=negatives)

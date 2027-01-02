# SPDX-License-Identifier: BSD-3-Clause
"""Replay real caller, allocator and WebP observations; never infer an error from empty output."""
import json

from spec import sha,read,need
from events import cal,capture
from roster import decode

CV,OP=cal.CONVERT,cal.OPTIONS
EX='WebPPictureSharpARGBToYUVA'
ENC='WebPEncode'
ALLOC='WebPPictureAllocYUVA'
IMPORT='WebPPictureImportRGBA'
ERROR='WebPEncodingSetError'
WRITE='WebPMemoryWrite'
ORDINARY=('WebPPictureARGBToYUVA','WebPPictureARGBToYUVADithered')
OUTER=dict(convert=CV,options=OP,encode=ENC,explicit=EX)


def picture(event):
    raw=bytes.fromhex(event['picture'])
    need(len(raw)==256,'WebP snapshot')
    def word(i,n=8):
        return int.from_bytes(raw[i:i+n],'little')
    return dict(argb=word(72),step=word(80,4),use=word(0,4),width=word(8,4),height=word(12,4),
                planes=[word(16),word(40,4),word(24),word(44,4),word(32),word(44,4),word(48),word(56,4)],
                writer=word(104),memory=word(224),error=word(136,4))


def treatment(item,kind,reg,old,new,ev,limit):
    need(item and item['kind']==kind and item['request']==2 and item['register']==reg
         and item['before']==old and item['after']==new,'wrong fault mechanism')
    need(ev['ns']<item['ns']<limit and all(item[k]==ev[k] for k in ('pc','sp','tid')),
         'wrong fault interval')


def ledger(trial,targets):
    bound={}
    seen=set()
    last=trial['start']
    changes=trial['changes']
    need([v['ns'] for v in changes]==sorted(v['ns'] for v in changes),'allocation timeline')
    sequence=sorted(changes+trial['events'],key=lambda v:v['ns'])
    for v in sequence:
        pc=v['pc']
        need(last<=v['ns']<=trial['end'],'allocation interval')
        last=v['ns']
        if 'op' in v:
            name=v['name']
            need(v['scope']==[[pc,True]],'allocation breakpoint scope')
            if v['op']=='arm':
                need(pc not in bound and v['bp'] not in seen,'reused active binding')
                seen.add(v['bp'])
                bound[pc]=(name,v['bp'])
                if name!='return':
                    need(targets.get(name)==pc,'allocator executable address')
            else:
                need(v['op']=='drop' and bound.pop(pc,None)==(name,v['bp']),'allocation removal')
        else:
            want=v['fn'] if v['kind']=='entry' else 'return'
            need(pc in bound and bound[pc][0]==want,'inactive allocator breakpoint')
    need(not bound,'residual allocation binding')
    need({v['name'] for v in changes if v['op']=='arm'}==set(targets)|{'return'},'allocator coverage')
    return seen


def allocation(t,j,i,op,owner,targets,action):
    trial,=[r for r in t['allocations'] if r['request']==i]
    need(op[0]['ns']<trial['start']<trial['end']<op[1]['ns'],'allocation outside conversion')
    ledger(trial,targets)
    rust=j['provider']=='B'
    arm=t['abi'].startswith('aarch64')
    deny=i==2 and j['mode']=='allocation'
    stack=[]
    names=[]
    entries,returns={},{}
    for v in trial['events']:
        fn=v['fn']
        need(v['tid']==t['pid'],'allocator thread')
        if v['kind']=='entry':
            need(owner(v['ret']).startswith('libsharpyuv'),'allocation outside provider')
            entries[fn]=v
            names.append(fn)
            stack.append(v)
        else:
            need(v['kind']=='return' and stack,'allocation unmatched return')
            prior=stack.pop()
            need(fn==prior['fn'] and prior['ret']==v['pc'] and prior['sp']+(0 if arm else 8)==v['sp'],
                 'allocation return pairing')
            returns[fn]=v
    pipeline='pipeline' in targets
    prefix=['pipeline','grow'] if pipeline else ['buffer0']
    need(not stack and names==(prefix+['__rust_alloc','__rdl_alloc','malloc'] if rust else ['malloc']),
         'allocation path')
    size=75 if rust and not pipeline else 72
    need(entries['malloc']['args'][0]==size,'required buffer size')
    ptr=returns['malloc']['result']
    need((ptr==0)==deny,'actual allocator return')
    if pipeline:
        grow=entries['grow']
        need(grow['ret']==targets['pipeline']+(0x164 if arm else 0x1d8)
             and grow['args'][1:]==[2,72],'first workspace')
        need(all(entries[k]['args']==[72,2] and returns[k]['result']==ptr
                 for k in ('__rust_alloc','__rdl_alloc')),'Rust allocation result')
        need(returns['grow']['vector']==([1,2,72] if deny else [0,ptr,72]),'Rust workspace result')
    elif rust:
        need(entries['buffer0']['args'][1]==75 and
             all(entries[k]['args']==[75,1] and returns[k]['result']==ptr
                 for k in ('__rust_alloc','__rdl_alloc')),'Rust allocation result')
        need(returns['buffer0']['vector']==([1<<63] if deny else [75,ptr,75]),'Rust scratch result')
    if deny:
        treatment(action,'allocation','x0' if arm else 'rdi',size,(1<<64)-1,entries['malloc'],returns['malloc']['ns'])
    return dict(allocator=names,requested=size,malloc=ptr,returned_null=ptr==0,
                malloc_event=entries['malloc']['ns'],caller=owner(entries['malloc']['ret']),
                rust_vector=returns['grow' if pipeline else 'buffer0']['vector'] if rust else None)


def status(j,i,begin,end,pid):
    bad=i==2 and j['mode']!='normal'
    need(begin['id']==end['id']==i and begin['pid']==end['pid']==pid,'request or process mismatch')
    need(begin['entry']==j['entry'],'entry mismatch')
    need(end['result']==int(not bad),'recovery failed' if i==3 else 'caller return')
    if j['who']=='webp':
        need(end['error']==int(bad),'picture error code')
        need([begin[k] for k in ('sharp','lossless','exact','preprocessing','quality','method','threads','initial')]
             ==[1,0,1,0,75,4,0,0],'new WebP configuration')
        need(all(begin[k]>0 for k in ('argb','picture','writer','config','rgba')) and end['use_argb']==0
             and min(end['planes'])>0 and end['planes'][1::2]==[5,3,3,5],'caller planes')
        if bad or j['entry']=='explicit':
            need(not (end['size'] or end['mem'] or end['capacity']),'unexpected writer output')
        else:
            need(end['mem'] and 0<end['bytes']==end['size']<=end['capacity'],'valid encoded output')
    else:
        args=begin['args']
        need(len(args)==16 and args[:3]==[args[0]+n for n in (0,1,2)] and args[3:6]==[4,20,8]
             and args[6:12]==[args[6],5,args[6]+25,3,args[6]+34,3]
             and args[12:15]==[9 if bad and j['mode']=='invalid' else 8,5,5]
             and (args[15]==begin['matrix'])==(j['entry']=='convert'),'direct arguments')
        need((end['storage']=='a5'*43)==bad,'direct output state')
    return bad


def output(j,i,folder,end,bad,src,decoder):
    path=folder/'files'/f'{i}.bin'
    if bad:
        need(not path.exists() and end['bytes']==0,'stale or empty failure output')
        return None,None
    raw=path.read_bytes()
    need(len(raw)==end['bytes']>0,'empty or truncated success')
    if j['entry']=='encode':
        need(raw[:4]==b'RIFF' and int.from_bytes(raw[4:8],'little')+8==len(raw)
             and raw[8:16]==b'WEBPVP8X','WebP framing')
        pos=12
        tags=[]
        while pos<len(raw):
            tags.append(raw[pos:pos+4])
            length=int.from_bytes(raw[pos+4:pos+8],'little')
            need(length>0,'empty chunk')
            pos+=8+length+(length&1)
        need(pos==len(raw) and tags==[b'VP8X',b'ALPH',b'VP8 '],'lossy WebP chunks')
        rgba=decode(raw,5,5,decoder)
        need(rgba[3::4]==src[3::4],'decoded alpha')
        return raw,rgba
    if j['entry']=='explicit':
        need(len(raw)==68 and raw[43:]==src[3::4],'explicit YUVA')
    else:
        need(len(raw)==43 and raw.hex()==end['storage'],'direct YUV')
    return raw,None


def segment(pairs,fn,i):
    return [(a,z) for a,z in pairs.get(fn,[]) if a['request']==i]


def single(pairs,fn,i):
    found=segment(pairs,fn,i)
    need(len(found)==1,'expected one '+fn)
    return found[0]


def inside(a,b):
    return a[0]['ns']<b[0]['ns']<b[1]['ns']<a[1]['ns']


def web_events(i,j,begin,end,pairs,cv,bad,src,raw):
    pic=begin['picture']
    imp=single(pairs,IMPORT,i)
    explicit=single(pairs,EX,i)
    alloc=single(pairs,ALLOC,i)
    outer=single(pairs,OUTER[j['entry']],i)
    need(imp[0]['args']==[pic,begin['rgba'],20] and imp[1]['result']==1 and imp[0]['input']==src.hex()
         and imp[1]['ns']<outer[0]['ns'],'fresh RGBA import')
    pre=picture(outer[0])
    need(pre['argb']==begin['argb'] and pre['use']==1 and pre['writer']==begin['writer']
         and pre['step']==pre['width']==pre['height']==5 and not pre['memory']
         and not any(pre['planes']) and not pre['error'],'fresh picture')
    need(explicit[0]['args']==[pic] and explicit[1]['result']==outer[1]['result']==end['result']
         and picture(outer[1])['error']==picture(explicit[1])['error']==end['error'],'WebP return path')
    need(alloc[0]['args']==[pic] and alloc[1]['result']==1 and inside(explicit,alloc)
         and alloc[1]['ns']<cv[0]['ns'] and inside(explicit,cv),'YUVA allocated before SharpYUV')
    allocated=picture(alloc[1])
    need(allocated['memory'] and not allocated['error'] and allocated['planes']==end['planes']
         and picture(cv[0])==allocated and not picture(cv[1])['error'],'YUVA ownership')
    need(cv[0]['caller'].startswith('libwebp') and cv[0]['args'][6:12]==end['planes'][:6]
         and cv[0]['args'][:3]==[pre['argb']+v for v in (2,1,0)],'picture to conversion arguments')
    init,=[v[0] for v in segment(pairs,cal.INIT,i) if v[0]['init']!='preserve']
    need(init['init']=='callback' and init['args'][0] and init['caller'].startswith('libwebp')
         and alloc[1]['ns']<init['ns']<cv[0]['ns'],'external CPU policy')
    error=[x for x in segment(pairs,ERROR,i) if x[0]['args'][1]!=0]
    need(len(error)==int(bad),'missing or spurious OOM event')
    if bad:
        a,z=error[0]
        need(a['args']==[pic,1] and a['caller'].startswith('libwebp') and not picture(a)['error']
             and z['result']==0 and picture(z)['error']==1 and cv[1]['ns']<a['ns']<z['ns']<explicit[1]['ns'],
             'OOM origin and order')
    writes=segment(pairs,WRITE,i)
    if j['entry']=='encode':
        need(outer[0]['args']==[begin['config'],pic] and inside(outer,explicit),'encoder interval')
        if not bad:
            need(writes and all(a['args'][2]==pic and a['args'][1]*2==len(a['chunk']) and
                  z['result']==1 and inside(outer,(a,z)) and a['ns']>explicit[1]['ns'] for a,z in writes)
                 and ''.join(a['chunk'] for a,_ in writes)==raw.hex(),'writer and file association')
    else:
        need(not segment(pairs,ENC,i),'unexpected encoder call')
    if bad or j['entry']=='explicit':
        need(not writes,'output after failure')
    return dict(yuv_allocated=alloc[1]['result'],allocation_end=alloc[1]['ns'],
                picture=pic,planes=end['planes'],error_event=error[0][0]['ns'] if bad else None,
                writer_calls=len(writes),explicit_return=explicit[1]['result'],api_return=outer[1]['result'])


def observation(t,j,i,begin,end,src,raw,bad,pairs,ev,owner,targets):
    op=single(pairs,OP,i)
    outer=single(pairs,OP if j['entry']=='options' else CV,i)
    need((not segment(pairs,CV,i) if j['entry']=='options' else inside(outer,op)),'delegation')
    internal=bad and j['mode']!='external'
    need(op[1]['result']==outer[1]['result']==int(not internal),'provider return')
    treatment_info=t['treatments'][0] if bad and j['phase']=='FI' else None
    if j['mode']=='external' and bad:
        _,z=outer
        err,=[a for a,_ in segment(pairs,ERROR,i) if a['args'][1]]
        treatment(treatment_info,'external','x0' if t['abi'].startswith('aarch64') else 'rax',1,0,z,err['ns'])
        need(z['delivered']==0,'external return')
    else:
        need('delivered' not in outer[1],'unexpected external override')
    need(outer[1].get('delivered',outer[1]['result'])==end['result'],'return received')
    web=j['who']=='webp'
    buf=bytearray(src)
    if web:
        buf[0::4],buf[2::4]=src[2::4],src[0::4]
    else:
        need(outer[0]['args']==begin['args'] and outer[0]['matrix_ptr']==begin['matrix']
             and outer[0]['caller'] in ('direct','direct.o'),'16 direct arguments')
        init=single(pairs,'SharpYuvOptionsInitInternal',i)
        need(init[1]['result']==1 and init[0]['args'][0]==begin['matrix'] and
             init[1]['ns']<outer[0]['ns'] and (j['entry']!='options' or
             init[0]['args'][1]==begin['args'][15]),'fresh options')
    for a,z in (op,outer):
        need(a['input']==buf.hex() and a['args'][:15]==outer[0]['args'][:15]
             and a['args'][3:6]==[4,20,8] and a['args'][12:15]==[9 if bad and j['mode']=='invalid' else 8,5,5]
             and a['matrix']==cal.WEBP and a['matrix_ptr']==outer[0]['matrix_ptr']
             and a.get('transfer',13)==13,'SharpYUV inputs')
        need(z['planes']==op[1]['planes'],'delegated result')
        if internal:
            need(a['planes']==z['planes'],'failed conversion wrote planes')
        elif raw is not None and j['entry']!='encode':
            need(''.join(z['planes'])==raw[:43].hex(),'conversion planes to file')
    kernels=[capture.KERNELS[v['fn']] for v in ev if v['kind']=='kernel' and op[0]['ns']<v['ns']<op[1]['ns']]
    expected=capture.expected_kernel(t['abi'].startswith('aarch64'),j['provider']=='B','auto',True)
    need(set(kernels)==(set() if internal else {expected}),'kernel dispatch')
    result=dict(sharp_start=outer[0]['ns'],sharp_end=outer[1]['ns'],sharp_return=outer[1]['result'],
                with_options=op[1]['result'],delivered=end['result'],kernel=kernels[0] if kernels else None,
                sharp_yuv=sha(bytes.fromhex(''.join(op[1]['planes']))) if not internal else None,
                treatment=treatment_info)
    if not (bad and j['mode']=='invalid'):
        result['allocation']=allocation(t,j,i,op,owner,targets,treatment_info)
    if web:
        result.update(web_events(i,j,begin,end,pairs,outer,bad,src,raw))
    return result


def inspect(f,j,t,pairs,ev,owner,targets,inputs,decoder):
    lines=[json.loads(l) for l in (f/'stdout').read_bytes().splitlines()]
    need(len(lines)==6 and not (f/'stderr').stat().st_size,'caller log')
    need(len(t['treatments'])==int(j['phase']=='FI'),'wrong fault count')
    if j['phase']!='F2':
        ids=[v['request'] for v in t['allocations']]
        need(ids==([1,3] if j['mode']=='invalid' else [1,2,3]),'allocation set')
        need(not any(fn in pairs for fn in ORDINARY),'ordinary YUV fallback')
        need(all(v['tid']==t['pid'] for v in ev),'request thread')
        for fn,entries in pairs.items():
            for a,z in entries:
                need(a['request']==z['request'] and
                     (a['request'] in (1,2,3) or fn in ('SharpYuvGetVersion','SharpYuvGetConversionMatrix')
                      or (fn==ERROR and a['args'][1]==0)),'unbound event')
        need(sum(len(v) for k,v in pairs.items() if k==OP)==3,'missing delegated call')
    records=[]
    chunks=[]
    for field in (('argb','picture','rgba','writer','config') if j['who']=='webp' else ()):
        need(len({l[field] for l in lines[::2]})==3,'reused picture or writer')
    if j['who']=='direct':
        for k in (0,6):
            need(len({l['args'][k] for l in lines[::2]})==3,'reused direct storage')
    expected=set()
    for i,(begin,end) in enumerate(zip(lines[::2],lines[1::2]),1):
        src=inputs[(i-1)*100:i*100]
        bad=status(j,i,begin,end,t['pid'])
        raw,rgba=output(j,i,f,end,bad,src,decoder)
        if raw:
            expected.add(f'{i}.bin')
        proof=None if j['phase']=='F2' else observation(t,j,i,begin,end,src,raw,bad,pairs,ev,owner,targets)
        row=dict(id=i,job=j['id'],pid=t['pid'],ticks=t['ticks'],entry=j['entry'],stage=j['stage'],
                 mode=j['mode'],phase=j['phase'],input=sha(src),result=end['result'],error=end.get('error'),
                 bytes=end['bytes'],output=sha(raw) if raw else None,decoded=sha(rgba) if rgba else None,
                 proof=proof)
        records.append(row)
        chunks.append((raw,rgba))
    need(expected==set(k.name for k in (f/'files').iterdir()),'output request set')
    need(len({r['output'] for r in records})==3,'repeated output')
    return records,chunks

# SPDX-License-Identifier: BSD-3-Clause
"""Instrumentation for our isolated VM. No library patches or preload."""
from pathlib import Path
import sys
import gdb

sys.path[:0] = ['/tools/d1','/suite']
import observe as obs
import calibration
from collections import defaultdict
from spec import need, read

CONVERT = 'SharpYuvConvert'
OPTIONS = CONVERT+'WithOptions'
IMPORT = 'WebPPictureImportRGBA'
ALLOC = 'WebPPictureAllocYUVA'
ERROR = 'WebPEncodingSetError'
EXPLICIT = 'WebPPictureSharpARGBToYUVA'
ENCODE = 'WebPEncode'
WRITE = 'WebPMemoryWrite'
control = obs.record
read_args = obs.arguments


def arguments(fn,sp):
    n = {IMPORT:3,ALLOC:1,ERROR:2,WRITE:3,'SharpYuvOptionsInitInternal':2}.get(fn)
    if n:
        return dict(args=[obs.reg(r) for r in obs.arg_regs[:n]])
    return read_args(fn,sp)


def address(sym):
    code = obs.trace['maps']['files'][sym['path']]['code']
    pc, = [a+sym['offset']-o for a,b,o in code if o<=sym['offset']<o+b-a]
    return pc


def memory(addr,n):
    return bytes(obs.inferior.read_memory(addr,n)).hex()


def mark(op,addr,name):
    if op=='arm':
        need(addr not in obs.active,'duplicate test site')
        bp = gdb.Breakpoint(f'*{addr:#x}')
        bp.silent = True
        obs.active[addr] = bp
        probes[addr] = name
    else:
        bp = obs.active.pop(addr)
        need(probes.pop(addr)==name,'wrong test site')
    number = bp.number
    effective = [[int(x.address),x.enabled and bp.enabled] for x in bp.locations]
    need(effective==[[addr,True]] and not bp.thread and not bp.condition,'allocation scope')
    if op=='drop':
        bp.delete()
        need(not bp.is_valid(),'test probe still present')
    trial['changes'].append(dict(ns=obs.clock(),op=op,name=name,pc=addr,bp=number,scope=effective))


def arm():
    global trial
    need(not probes and not stack,'overlapping allocation scope')
    if obs.cfg['who']=='webp':
        allocs = [v for v in obs.trace['events'] if v.get('request')==request and v['fn']==ALLOC]
        a = obs.trace['events'][-1]['args']
        need(len(allocs)==2 and allocs[0]['args']==[pic] and allocs[1]['result']==1
             and min(a[6],a[8],a[10])>0 and obs.read(pic+16,'<3Q')==a[6:11:2],
             'YUVA allocation must precede injection')
    trial = dict(request=request,events=[],changes=[],start=obs.clock())
    obs.trace['allocations'].append(trial)
    sites = obs.cfg['aux']
    for sym in [v for v in sites if v['fn']=='pipeline'] or sites:
        mark('arm',address(sym),sym['fn'])


def perturb(kind,register,expected,value):
    need(request==2 and obs.cfg['mode']==kind and obs.cfg['phase']=='FI'
         and not obs.trace['treatments'],'injection guard')
    old = obs.reg(register)
    need(old==expected,'unexpected original value')
    obs.command('set $'+register+' = '+hex(value))
    actual = obs.reg(register)
    need(actual==value,'injection readback')
    obs.trace['treatments'].append(dict(request=request,kind=kind,register=register,
        pc=obs.reg(obs.pc_reg),sp=obs.reg(obs.sp_reg),before=old,after=actual,
        tid=gdb.selected_thread().ptid[1],ns=obs.clock()))


def allocation(pc):
    symbol = probes[pc]
    sp = obs.reg(obs.sp_reg)
    tid = gdb.selected_thread().ptid[1]
    if symbol!='return':
        ret = obs.reg('x30') if obs.arm else obs.read(sp,'<Q')[0]
        args = [obs.reg(reg) for reg in obs.arg_regs[:3 if symbol=='grow' else 2]]
        ev = dict(kind='entry',fn=symbol,pc=pc,sp=sp,tid=tid,ret=ret,args=args,ns=obs.clock())
        trial['events'].append(ev)
        stack.append(ev)
        if ret not in probes:
            mark('arm',ret,'return')
        if symbol=='pipeline':
            for target in obs.cfg['aux']:
                if target['fn']!='pipeline':
                    mark('arm',address(target),target['fn'])
        if symbol=='malloc':
            pipeline = stack[0]['fn']=='pipeline'
            size = 75 if obs.cfg['provider']=='B' and not pipeline else 72
            need(args[0]==size,f"unexpected allocation {args[0]} at {ret:#x}")
            if obs.cfg['provider']=='B':
                prefix = ['pipeline','grow'] if pipeline else ['buffer0']
                need([v['fn'] for v in stack]==prefix+['__rust_alloc','__rdl_alloc','malloc'],
                     'wrong Rust allocation site')
            if request==2 and obs.cfg['mode']=='allocation':
                # glibc rejects this test-only size before touching the heap.
                # Observe the allocator and provider returns without changing either.
                perturb('allocation',obs.arg_regs[0],size,(1<<64)-1)
    else:
        need(stack and stack[-1]['ret']==pc,'allocator return')
        while stack and stack[-1]['ret']==pc:
            ev = stack.pop()
            need(sp==ev['sp']+(0 if obs.arm else 8),'allocator stack')
            trial['events'].append(dict(kind='return',fn=ev['fn'],pc=pc,sp=sp,tid=tid,
                                        result=obs.reg(obs.result_reg),ns=obs.clock()))
            if ev['fn']=='grow':
                trial['events'][-1]['vector'] = obs.read(ev['args'][0],'<3Q')
                for addr,name in list(probes.items()):
                    if name!='return':
                        mark('drop',addr,name)
            if ev['fn'].startswith('buffer'):
                head = obs.read(ev['args'][0],'<Q')[0]
                trial['events'][-1]['vector'] = ([head] if head==1<<63 else obs.read(ev['args'][0],'<3Q'))
        mark('drop',pc,'return')
        if not stack:
            for addr,name in list(probes.items()):
                mark('drop',addr,name)
            trial['end'] = obs.clock()


def record():
    global request,pic,output_ptrs
    pc = obs.reg(obs.pc_reg)
    if pc in probes:
        allocation(pc)
        return
    start = len(obs.trace['events'])
    control()
    if obs.cfg['who']=='client':
        return
    for ev in obs.trace['events'][start:]:
        fn = ev['fn']
        entering = ev['kind']=='enter'
        if entering and fn in (IMPORT,'SharpYuvOptionsInitInternal'):
            request += 1
            if fn==IMPORT:
                pic = ev['args'][0]
        ev['request'] = request
        if fn==ERROR:
            if entering:
                obs.trace['error_target']=ev['args'][0]
            target = obs.trace['error_target']
            if target!=pic:
                ev['request']=0
            ev['picture']=memory(target,256)
        if fn in (IMPORT,ALLOC,EXPLICIT,ENCODE,CONVERT,OPTIONS) and pic:
            ev['picture'] = memory(pic,256)
        if entering and fn==IMPORT:
            ev['input'] = memory(ev['args'][1],100)
        if entering and fn in (CONVERT,OPTIONS):
            a = ev['args']
            ev['input'] = memory(min(a[:3]),100)
            output_ptrs = [(a[k],n) for k,n in ((6,25),(8,9),(10,9))]
            ev['planes'] = [memory(p,n) for p,n in output_ptrs]
            if fn==OPTIONS and a[12]==8:
                arm()
        if entering and fn==WRITE:
            need(0<ev['args'][1]<4096,'writer length')
            ev['chunk']=memory(*ev['args'][:2])
        if not entering and fn in (CONVERT,OPTIONS):
            ev['planes'] = [memory(p,n) for p,n in output_ptrs]
        if not entering and fn==OPTIONS:
            need(not probes and not stack,'allocation not completed')
        if ev['kind']=='return' and fn==CONVERT and request==2 and obs.cfg['mode']=='external':
            # Separate libwebp control, after successful unmodified conversion.
            need(ev['result']==1 and pic,'external control precondition')
            perturb('external',obs.result_reg,1,0)
            ev['delivered'] = obs.reg(obs.result_reg)


def gate(j,out):
    # Recheck the independent M1 call log before the first observed control.
    # During static calibration use nesting. Offline we resolve every actual caller from the map.
    events = []
    depth = defaultdict(int)
    for event in obs.trace['events']:
        e = dict(event)
        if e['fn'] in (CONVERT,OPTIONS,'SharpYuvInit'):
            if e['kind']=='enter':
                if depth[e['tid']] and j['root']=='/static':
                    e['caller']='libsharpyuv.a'
                depth[e['tid']]+=1
            else:
                depth[e['tid']]-=1
        events.append(e)
    args=(j['mode'],(out/'stdout').read_bytes(),(out/'files/planes').read_bytes(),events,obs.arm)
    summary=calibration.validate(*args)
    summary['controls']=calibration.negatives(*args)
    from spec import write
    write(out/'gate.json',summary)


def main():
    global probes,stack,request,pic
    need('FaultVM=1' in Path('/proc/cmdline').read_text(),'offline guest only')
    obs.command('set pagination off')
    obs.command('set confirm off')
    obs.command('set print thread-events off')
    obs.command('set auto-solib-add off')
    obs.arguments = arguments
    obs.record = record
    exe = None
    controls=set()
    for j in read('/batch.json'):
        with open('/dev/console','w') as console:
            print(j['id'],obs.clock()//1000000,file=console)
        target = j['root']+j['argv'][0]
        if target!=exe:
            obs.command('file '+target)
            exe = target
        probes,stack,request,pic = {},[],0,0
        out = Path('/results')/j['id']
        out.mkdir()
        dest = Path(j['root']+j['argv'][-1])
        if j['who']=='client':
            dest = dest.parent
        dest.mkdir()
        if j['phase']=='FI':
            need(j['entry'] in controls,'missing healthy run')
        obs.initialize(out,j)
        obs.trace.update(treatments=[],allocations=[])
        obs.observe()
        need(obs.trace['exit']==0 and obs.trace['argv']==j['argv'],'client failure')
        need(len(obs.trace['treatments'])==int(j['phase']=='FI') and not probes,'injection count')
        dest.rename(out/'files')
        if j['phase']=='F0':
            gate(j,out)
        elif j['phase']=='F1':
            expected = 2 if j['mode']=='invalid' else 3
            need(len(obs.trace['allocations'])==expected,'known allocation count')
            if j['mode']=='normal':
                for scope in obs.trace['allocations']:
                    ret, = [v for v in scope['events'] if v['fn']=='malloc' and v['kind']=='return']
                    need(ret['result']!=0,'unhealthy allocation control')
                controls.add(j['entry'])
    Path('/done').touch(exist_ok=False)


main()

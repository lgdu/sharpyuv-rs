# SPDX-License-Identifier: BSD-3-Clause
"""Reconcile the caller, actual provider events, input storage and effective planes."""
from collections import Counter
from functools import lru_cache
from hashlib import sha256
import csv
import struct

import c_grid
import capture
from c_grid import PRESETS, BLOCK, PLANES
from probes import CONVERT, OPTIONS, INIT, COMPUTE, OPTINIT, VERSION, PRESET
from spec import need, INPUT_SIZE

KNOWN = [[1,8,8,0,13,CONVERT],[2,12,12,5,9,OPTIONS]]


def catalog(cases):
    expected = [[i,*key,fn] for i,(key,fn) in enumerate(zip(c_grid.CASES,c_grid.ENTRIES),1)]
    need(cases==expected and len(cases)==1152 and c_grid.EXPECTED=={CONVERT:72,OPTIONS:1080},
         'independent roster')
    return dict(c_grid.EXPECTED)


def reject(fn, reason, *args):
    try:
        fn(*args)
    except ValueError as exc:
        if str(exc)==reason:
            return reason
        raise
    raise ValueError('accepted fault '+reason)


def sha(data):
    return sha256(data).hexdigest()


@lru_cache(None)
def pixels(data,ib,layout):
    # Verify recorded bytes; never substitute a reconstructed input on replay.
    size = 1 if ib==8 else 2
    step = [3,1,4,3,3,3][layout]*size
    pitch = 35*step + (6*size if layout>=2 else 0)
    starts = [0,13*pitch,26*pitch] if layout==1 else [0,size,2*size]
    if layout==3:
        starts.reverse()
    remaining = bytearray(data)
    need(len(data)==INPUT_SIZE,'short input')
    for k,offset in enumerate(starts):
        for j in range(13):
            for i in range(35):
                loc = offset+j*pitch+i*step
                value = int.from_bytes(data[loc:loc+size],'little')
                need(value==(987*i+1237*j+9041*k+793*i*j)%(2**ib),'actual RGB')
                remaining[loc:loc+size] = b'\xcd'*size
    need(remaining==b'\xcd'*INPUT_SIZE,'input padding')
    origin = (12*pitch if layout>=4 else 0)+(34*step if layout==5 else 0)
    return sha(data),[s+origin for s in starts],step,pitch


def geometry(ob,layout):
    size = 1 if ob==8 else 2
    for name,width,height,cap,(length,fill) in zip('YUV',(35,18,18),(13,7,7),(39,19,20),PLANES):
        yield name,width*size,height,(cap if layout>=2 else width)*size,length,fill


def arguments(key,row,rgb,invalid):
    i,ib,ob,layout,tf,fn = key
    need(len(row)==21 and row[0]==i and row[18:20]==[tf,1],f'argument log {i}')
    args,mp,base = row[1:17],row[17],row[20]
    code,starts,step,pitch = pixels(rgb,ib,layout)
    sign = -1 if layout>=4 else 1
    need(args[:3]==[base+n for n in starts] and args[3:6]==[(-step if layout==5 else step),sign*pitch,ib]
         and args[12:15]==[9 if invalid else ob,35,13] and (args[15]==mp)==(fn==CONVERT)
         and min(mp,base,args[15])>0, f'input geometry {i}')
    regions = [(base,base+INPUT_SIZE),(mp,mp+48)]
    for idx,(_,_,h,stride,n,_) in zip([6,8,10],geometry(ob,layout)):
        need(args[idx+1]==sign*stride, f'output pitch {i}')
        addr = args[idx]-(h-1)*stride*(sign==-1)
        regions.append((addr,addr+n))
    regions.sort()
    need(all(a>0 and b<=c for (a,b),(c,_) in zip(regions,regions[1:])),f'overlapping storage {i}')
    return code


@lru_cache(maxsize=4096)
def planes(block,ob,layout,skip):
    need(len(block)==BLOCK,'short block')
    result = []
    pos = 48
    for name,width,h,pitch,length,fill in geometry(ob,layout):
        data = block[pos:pos+length]
        pos += length
        valid = []
        for y in range(h):
            row = data[y*pitch:(y+1)*pitch]
            need(row[width:]==bytes([fill])*(pitch-width),f'{name} padding row {y}')
            active = row[:width]
            need((active==bytes([fill])*width)==skip,f'{name} row {y} write')
            if ob>8 and not skip:
                need(max(struct.unpack('<'+'H'*(width//2),active))<2**ob,f'{name} range')
            valid.append(active)
        need(data[h*pitch:]==bytes([fill])*(length-h*pitch),name+' unused tail')
        result.append(sha(b''.join(valid[::-1] if layout>=4 else valid)))
    return result


def same(a,b,key):
    if a==b:
        return
    i,_,ob,layout,_,_ = key
    delta = next((j for j,(x,y) in enumerate(zip(a,b)) if x!=y),min(len(a),len(b)))
    if delta<48:
        raise ValueError(f'matrix request {i} coefficient {delta//4}')
    offset = delta-48
    for name,width,h,pitch,length,_ in geometry(ob,layout):
        if offset<length:
            y,x = divmod(offset,pitch)
            if y>=h or x>=width:
                raise ValueError(f'{name} padding request {i} byte {offset}')
            raise ValueError(f'{name} request {i} x={x//(1 if ob==8 else 2)} y={h-1-y if layout>=4 else y}')
        offset -= length
    raise ValueError(f'extra bytes request {i}')


def compare(a,b,cases):
    need(len(a)==len(b)==PRESETS+len(cases)*BLOCK,'differential size')
    need(a[:PRESETS]==b[:PRESETS],'preset difference')
    for key in cases:
        pos = PRESETS+(key[0]-1)*BLOCK
        same(a[pos:pos+BLOCK],b[pos:pos+BLOCK],key)


def caller(folder,who):
    with (folder/'events').open(newline='') as f:
        rows = csv.reader(f)
        need(next(rows)==['ndebug',str(int(who=='ndebug'))],'wrong assertion mode')
        return list(rows),(folder/'stdout').read_bytes()


def outer(events):
    return [v for v in events if v['kind']=='enter' and not v['caller'].startswith('libsharpyuv')]


def kernels(events,v,kernel):
    nested = [e for e in events[v['seq']:v['end']-1] if e['tid']==v['tid']]
    hits = [capture.KERNELS[e['fn']] for e in nested if e['kind']=='kernel']
    end = events[v['end']-1]
    need(set(hits)==({kernel} if end['result'] else set()),'kernel selection')
    return nested,len(hits)


def preamble(events,pending):
    need([v['fn'] for v in pending[:10]]==[VERSION]+[PRESET]*6+[OPTINIT,PRESET,OPTINIT],
         'version/presets/init sequence')
    values = [events[v['end']-1]['result'] for v in pending[:10]]
    need(values[0]==0x40002 and len(set(values[1:6]))==5 and all(values[1:6])
         and values[6:]==[0,0,values[1],0] and pending[7]['args']==[0,0]
         and pending[9]['args'][0]==values[1] and [v['args'] for v in pending[1:7]]==[[j] for j in range(6)]
         and pending[8]['args']==[0],'version/presets/init result')
    return iter(pending[10:])


def observed(events,it,key,row,matrix,job,arch):
    i,_,_,_,tf,fn = key
    compute,opt = next(it),next(it)
    need(compute['fn']==COMPUTE and compute['args'][1]==row[17] and opt['fn']==OPTINIT
         and opt['args'][0]==row[17] and events[opt['end']-1]['result']==row[19]==1,f'init {i}')
    if job['mode']=='skip':
        return None
    v = next(it)
    ok = int(job['mode']!='reject')
    need(v['fn']==fn and v['args']==row[1:17] and v['transfer']==tf and v['matrix_ptr']==row[17]
         and (fn!=OPTIONS or opt['args'][1]==v['args'][15]),f'ABI {i}')
    need(not ok or v['matrix']==matrix,f'matrix {i}')
    end = events[v['end']-1]
    need(end['result']==ok,f'provider return {i}')
    rust = job['provider']=='B'
    kernel = capture.expected_kernel(arch=='aarch64',rust,'auto',True)
    nested,n = kernels(events,v,kernel)
    direct = [e for e in nested if e['kind']=='enter']
    delegates = [e for e in direct if e['fn']==OPTIONS]
    init = [e for e in direct if e['fn']==INIT]
    need(len(delegates)==int(fn==CONVERT) and len(init)==(0 if rust else ok)
         and len(direct)==len(delegates)+len(init),f'internal calls {i}')
    for child in delegates:
        need(child['args'][:15]==v['args'][:15] and child['transfer']==tf
             and child['matrix_ptr']==row[17] and child['matrix']==matrix
             and events[child['end']-1]['result']==ok,f'delegated options {i}')
    need(all(e['init']=='preserve' for e in init),'policy changed')
    return [v['seq'],end['seq'],end['result'],len(delegates),kernel if n else None,n,len(init)]


def inspect(folder,job,arch,events,cases):
    rows,data = caller(folder,job['who'])
    mode = job['mode']
    keys = KNOWN if mode=='known' else cases[:1] if mode=='reject' else cases
    counts = c_grid.verify(rows,data) if mode=='grid' else None
    args = [list(map(int,line.split(','))) for line in (folder/'arguments').read_text().splitlines()]
    rgb = (folder/'inputs').read_bytes()
    need(len(args)==len(keys) and len(rgb)==INPUT_SIZE*len(keys),'request inputs')
    need(len(data)==PRESETS+BLOCK*len(keys)*(mode!='reject'),'data framing')
    it = None
    if job['phase']!='F2':
        need(len({v['tid'] for v in events})==1,'grid thread')
        it = preamble(events,outer(events))
    else:
        need(not events,'probes on F2')
    results = []
    pos = 0
    for key,row in zip(keys,args,strict=True):
        i,ib,ob,layout,tf,fn = key
        code = arguments(key,row,rgb[(i-1)*INPUT_SIZE:i*INPUT_SIZE],mode=='reject')
        off = PRESETS+(i-1)*BLOCK
        block = data[off:off+BLOCK]
        matrix = list(struct.unpack_from('<12i',block)) if block else None
        obs = observed(events,it,key,row,matrix,job,arch) if it else None
        steps = [('call',1),('return',int(mode!='reject')),('output',len(block))]
        if mode=='skip':
            steps = steps[2:]
        if mode=='reject':
            steps = steps[:2]
        measured = rows[pos:pos+len(steps)]
        need(measured==[[*map(str,key),kind,str(value)] for kind,value in steps],f'caller record {i}')
        pos += len(steps)
        if block:
            planes_hash = planes(block,ob,layout,mode=='skip')
        if mode=='grid':
            results.append([i,fn,int(measured[0][-1]),int(measured[1][-1]),int(measured[2][-1]),
                            code,sha(block),*planes_hash,obs])
    need(pos==len(rows) and (it is None or next(it,None) is None),'extra caller or provider events')
    if counts:
        for fn,values in counts.items():
            group = [r for r in results if r[1]==fn]
            need(all(values[k]==len(group)==c_grid.EXPECTED[fn] for k in
                     ('started','returned','successful','outputs')),'inconsistent counts')
            hits = [r[-1] for r in group if r[-1] is not None]
            values['observed'] = len(hits) if it else None
            values['delegated'] = sum(h[3] for h in hits) if it else None
    return counts,results,rows,data


def faults(good,skipped,rejected,cases):
    rows,data = good
    skip,filled = skipped
    failed,short = rejected
    need(len(skip)==len(cases) and len(filled)==len(data) and filled!=data and len(failed)==2
         and failed[-1][-2:]==['return','0'] and len(short)==PRESETS,'fault not triggered')
    verify = c_grid.verify
    controls = dict(skip=reject(verify,'missing call at 1',skip,filled),
                    duplicate=reject(verify,'wrong request key at 2',rows[:3]+rows[:3]+rows[6:],data),
                    stale=reject(verify,'conversion failed at 1',failed+rows[2:],data),
                    truncated=reject(verify,'short output at 1152',rows,data[:-1]))
    verify(rows,data)
    reject(verify,'untouched plane at 1',rows,filled)
    for field,delta,why in [('matrix',0,'matrix request 1 coefficient 0'),('Y',48,'Y request 1 x=0 y=0'),
                           ('U',1062,'U request 1 x=0 y=0'),('V',1328,'V request 1 x=0 y=0'),
                           ('padding',48+455,'Y padding request 1 byte 455')]:
        block = data[PRESETS:PRESETS+BLOCK]
        altered = bytearray(block)
        altered[delta] ^= 1
        controls[field] = reject(same,why,block,altered,cases[0])
    pad = PRESETS+32*BLOCK
    altered = bytearray(data[pad:pad+BLOCK])
    altered[48+35] ^= 1
    controls['stride'] = reject(planes,'Y padding row 0',bytes(altered),8,2,False)
    return controls

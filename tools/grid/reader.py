# SPDX-License-Identifier: BSD-3-Clause
"""Parse original Linux tracefs data. Guest F0 and offline pass share this decoder."""
import re
import struct
from collections import Counter, defaultdict
from functools import lru_cache
from pathlib import Path

import calibration
from probes import API, INIT, CONVERT, OPTIONS, COMPUTE, VERSION, PRESET, OPTINIT
from spec import need, read, ROOTS

LINE = re.compile(r'\s*(\S+)-(\d+)\s+\(\s*(\d+|-+)\)\s+\[(\d+)\]\s+\S+\s+'
                  r'(\d+)\.(\d+): (grid_(in|out)(\d+)): \((0x\w+)(?: <- (0x\w+))?\)(?: (.*))?')
BOTH = (CONVERT, OPTIONS)


def parse(raw, record, obj, root, static_owner=None):
    proc = record['process']
    pid = proc['pid']
    code = []
    for line in proc['maps'].splitlines():
        fields = line.split(None,5)
        if len(fields)==6 and 'x' in fields[1] and fields[5].startswith(root+'/'):
            lo, hi = (int(x,16) for x in fields[0].split('-'))
            code.append((lo, hi, int(fields[2],16),fields[5][len(root):]))
    syms = obj['symbols']
    addresses = []
    for sym in syms:
        offset = sym['offset']
        pc, = [lo+offset-start for lo,hi,start,name in code
               if name==obj['path'] and start<=offset<start+hi-lo]
        addresses.append(pc)
    biases = {pc-s['va'] for pc,s in zip(addresses,syms)}
    need(len(biases)==1,'ELF bias')
    bias, = biases

    @lru_cache(None)
    def owner(pc, nested):
        file, = [name for lo,hi,_,name in code if lo<=pc-1<hi]
        if file==obj['path']==proc['argv'][0]:
            if static_owner:
                return static_owner(pc-1-bias)
            # Guest calibration gate only. Offline verdict requires the actual ld map.
            return 'libsharpyuv' if nested else 'client'
        need(file in (obj['path'],proc['argv'][0]),'caller mapping')
        return Path(file).name

    events = []
    stacks = defaultdict(list)
    cpus, counts = Counter(),Counter()
    last = {}
    for line in raw.splitlines():
        if line.startswith('#') or not line:
            continue
        match = LINE.fullmatch(line)
        need(match,'malformed event '+line[:100])
        comm,t,g,cpu,sec,frac,key,kind,index,pc,ret,fields = match.groups()
        tid = int(t)
        ns = int(sec)*10**9+int(frac.ljust(9,'0'))
        need(comm==Path(proc['exe']).name and g==str(pid),'thread identity '+line[:100])
        need(record['release']-1000<=ns<=record['stop']+1000 and ns>=last.get(tid,0),'event interval')
        last[tid] = ns
        counts[key] += 1
        cpus['cpu'+str(int(cpu))] += 1
        idx = int(index)
        sym = syms[idx]
        fn = sym['fn']
        frame = stacks[tid]
        ip = int(ret or pc,16)
        need(ip==addresses[idx] and (kind=='out')==bool(ret),'unbound address')
        values = {}
        for item in (fields or '').split():
            k,v = item.split('=')
            need(k not in values,'duplicate probe field')
            values[k] = int(v,0)
        event = dict(tid=tid,fn=fn,ns=ns,pc=ip,seq=len(events)+1)
        if ret:
            need(frame and frame[-1]['fn']==fn,'trace return pairing')
            start = frame.pop()
            need(int(pc,16)==start['origin'],'return address')
            event.update(kind='return',result=None if fn in (INIT,COMPUTE) else values.pop('value'),
                         start=start['seq'])
            start['end'] = event['seq']
        else:
            origin = values.pop('caller')
            caller = owner(origin,bool(frame))
            internal = caller.startswith('libsharpyuv')
            need(internal==bool(frame),'trace caller nesting '+fn+' '+caller)
            event.update(origin=origin,caller=caller,kind='enter' if fn in API else 'kernel')
            args = []
            while 'a'+str(len(args)) in values:
                args.append(values.pop('a'+str(len(args))))
            event['args'] = args
            if fn in BOTH:
                event.update(matrix_ptr=values.pop('mat'),transfer=values.pop('tf') if fn==OPTIONS else 13,
                             matrix=[values.pop('m'+str(i)) for i in range(12)])
                need(len(args)==16,'16 parameters')
            elif fn==INIT:
                need(len(args)==1,'init argument')
                if internal:
                    need('special' in sym and args[0]==ip+sym['special'],'internal policy marker')
                    event['init']='preserve'
                else:
                    event['init']='callback' if args[0] else 'disable'
            else:
                need(len(args)==(2 if fn in (COMPUTE,OPTINIT) else int(fn==PRESET)), 'API arguments')
            if fn in API:
                frame.append(event)
            else:
                need(frame and frame[-1]['fn'] in BOTH,'unowned kernel')
        need(not values,'unexpected fields')
        events.append(event)
    need(not any(stacks.values()),'trace incomplete')
    for cpu, stats in record['stats'].items():
        data = dict(x.split(':',1) for x in stats.splitlines())
        need(all(int(data[k])==0 for k in ('overrun','commit overrun','dropped events','read events'))
             and int(data['entries'])==cpus[cpu],'lost events')
    need(set(record['stats'])=={'cpu0','cpu1'} and set(cpus)<=set(record['stats']), 'CPU set')
    header = re.search(r'entries-in-buffer/entries-written:\s*(\d+)/(\d+)',raw)
    need(header and tuple(map(int,header.groups()))==(len(events),len(events)), 'trace count')
    return events,counts,bias


def known(folder, events):
    entries = [v for v in events if v['kind']=='enter' and v['fn'] in BOTH and
               not v['caller'].startswith('libsharpyuv')]
    data = (folder/'stdout').read_bytes()
    rows = [list(map(int,s.split(','))) for s in (folder/'arguments').read_text().splitlines()]
    need(len(entries)==len(rows)==2 and len(data)==240+2*1608,'known requests')
    for i,(fn,tf) in enumerate(((CONVERT,13),(OPTIONS,9))):
        v,row = entries[i],rows[i]
        need(v['args']==row[1:17] and row[0]==i+1 and v['fn']==fn and v['transfer']==tf==row[18]
             and v['matrix_ptr']==row[17] and events[v['end']-1]['result']==1
             and v['matrix']==list(struct.unpack_from('<12i',data,240+i*1608)), 'known binding')
    return dict(calls=len(entries))


def calibrate(folder, job, obj, arch, grade):
    rec = read(folder/'process.json')
    events,counts,_ = parse((folder/'trace').read_text(),rec,obj,ROOTS[grade])
    if job['mode']=='known':
        result = known(folder, events)
    else:
        args = (job['mode'],(folder/'stdout').read_bytes(),(folder/'planes').read_bytes(),events,arch=='aarch64')
        result = calibration.validate(*args)
        result['controls'] = calibration.negatives(*args)
    return dict(event_counts=counts,result=result)

# SPDX-License-Identifier: BSD-3-Clause
"""Only executed in the supplemental observer guest. Never change the inferior."""
from pathlib import Path
from collections import defaultdict
import sys
import gdb

sys.path[:0]=['/tools/d1','/suite']
import observe as obs
import calibration
from spec import need, read, write

original=obs.record
pictures={}


def record():
    n=len(obs.trace['events'])
    original()
    for v in obs.trace['events'][n:]:
        fn=v['fn']
        if fn=='WebPPictureImportRGBA' and v['kind']=='enter':
            src=obs.reg(obs.arg_regs[1])
            v.update(input=bytes(obs.inferior.read_memory(src,100)).hex(),stride=obs.reg(obs.arg_regs[2]))
        if fn!='WebPEncode':
            continue
        tid=v['tid']
        start=v['kind']=='enter'
        if start:
            pictures[tid]=v['args'][1]
        pic=pictures[tid] if start else pictures.pop(tid)
        writer,=obs.read(pic+104,'<Q')
        mem,size,cap=obs.read(writer,'<3Q')
        need(0<=size<=cap and size<4096,'writer bounds')
        v.update(picture=bytes(obs.inferior.read_memory(pic,256)).hex(),writer=writer,
                 data=bytes(obs.inferior.read_memory(mem,size)).hex() if size else '',size=size)


def calibrate(j,out):
    events=[]
    depth=defaultdict(int)
    for raw in obs.trace['events']:
        v=dict(raw)
        if v['fn'] in (calibration.CONVERT,calibration.OPTIONS,calibration.INIT):
            if v['kind']=='enter':
                if depth[v['tid']] and j['root']=='/static':
                    v['caller']='libsharpyuv.a'
                depth[v['tid']]+=1
            else:
                depth[v['tid']]-=1
        events.append(v)
    args=(j['mode'],(out/'stdout').read_bytes(),(out/'files/planes').read_bytes(),events,obs.arm)
    gate=calibration.validate(*args)
    gate['controls']=calibration.negatives(*args)
    write(out/'gate.json',gate)


def main():
    need('FaultVM=1' in Path('/proc/cmdline').read_text(),'offline guest only')
    for cmd in ('pagination off','confirm off','print thread-events off','auto-solib-add off'):
        obs.command('set '+cmd)
    obs.record=record
    exe=None
    for j in read('/batch.json'):
        with open('/dev/console','w') as console:
            print(j['id'],obs.clock()//1000000,file=console)
        target=j['root']+j['argv'][0]
        if target!=exe:
            obs.command('file '+target)
            exe=target
        out=Path('/results')/j['id']
        out.mkdir()
        dest=Path(j['root']+j['argv'][-1])
        if j['who']=='client':
            dest=dest.parent
        dest.mkdir()
        obs.initialize(out,j)
        obs.trace.update(treatments=[],allocations=[])
        obs.observe()
        need(obs.trace['exit']==0 and obs.trace['argv']==j['argv'] and not pictures,'client failure')
        dest.rename(out/'files')
        if j['who']=='client':
            calibrate(j,out)
        elif j['mode']=='known':
            for name in ('WebPEncode','SharpYuvConvert','SharpYuvConvertWithOptions'):
                pair=[v for v in obs.trace['events'] if v['fn']==name]
                need(len(pair)==2 and pair[1]['result']==1,'known binding')
    Path('/done').touch(exist_ok=False)


main()

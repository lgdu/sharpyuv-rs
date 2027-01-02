# SPDX-License-Identifier: BSD-3-Clause
"""Supplement to the frozen judgments. Split F1 CPU and F3 process intervals without pooling."""
from collections import defaultdict
import csv
import hashlib
import json
from pathlib import Path
from statistics import median
import struct
import sys


def check(ok,why):
    if not ok:
        raise ValueError(why)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def load(path):
    return json.loads(path.read_bytes())


def kernel_segments(raw,stat):
    events=[]
    pos=0
    while pos<len(raw):
        tag,_,size=struct.unpack_from('<IHH',raw,pos)
        check(size>=24 and pos+size<=len(raw),'truncated mapping')
        rec=raw[pos:pos+size]
        pos+=size
        stamp,=struct.unpack_from('<Q',rec,size-8)
        pid,=struct.unpack_from('<I',rec,8)
        path=rec[72:-8].split(b'\0')[0].decode() if tag==10 else ''
        check(pid==stat['pid'],'wrong pid')
        events.append((tag,stamp,path))
    check(events[0][0]==3 and events[-1][0]==4 and all(k==10 for k,_,_ in events[1:-1]),'CLI lifecycle')
    files=[Path(name).name for k,_,name in events if k==10 and name!='[vdso]']
    check('cwebp' in files and 'libsharpyuv.so.0.1.2' in files,'missing CLI mapping')
    boundaries=[stat['start'],events[0][1],events[-2][1],events[-1][1],stat['end']]
    check(boundaries==sorted(boundaries),'unordered kernel times')
    return [b-a for a,b in zip(boundaries,boundaries[1:])],files


def intervals(t):
    check(t['exit']==0 and len(t['events'])==t['event_count'],'F1 trace')
    stack=[]
    parts=defaultdict(list)
    for event in t['events']:
        check(event['cpu_pid']==t['pid'] and event['tid']==t['pid'],'F1 single-thread CPU clock')
        if event['kind']=='kernel':
            parts['kernel'].append((event['cpu_ns'],event['fn']))
        elif event['kind']=='enter':
            stack.append(event)
        else:
            a=stack.pop()
            check(event['kind']=='return' and event['fn']==a['fn'] and
                  a['ret']==event['pc'] and a['cpu_ns']<=event['cpu_ns'],'F1 nested pair')
            parts[event['fn']].append((a['cpu_ns'],event['cpu_ns']))
    check(not stack and len(parts['kernel'])==1,'F1 pairing')
    check(len(parts['SharpYuvConvert'])==len(parts['SharpYuvConvertWithOptions']),'inner conversion count')
    return parts


def save(folder,key,rows):
    with (folder/(key+'.csv')).open('x',newline='') as f:
        stream=csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator='\n')
        stream.writeheader()
        stream.writerows(rows)


def analyze(root,dest):
    check(not dest.exists() and sys.flags.isolated and sys.flags.no_site,'empty output and isolated runtime')
    e=root/'evidence'
    manifest=load(e/'manifest.json')
    key=sha((e/'manifest.json').read_bytes())
    check(key==load(e/'seal.json')['manifest'],'raw seal')
    origin=root/'origin'
    lock=(origin/'f3-lock.json').read_bytes()
    check(sha(lock)=='278f8a3252d676f1c91db8664b48b72892dcc248e6c8666ba469bcd4fe7e0026','lock')
    def raw(f):
        data=f.read_bytes()
        check(manifest[str(f.relative_to(e))]==[len(data),sha(data)],'raw mismatch')
        return data
    cpu=[]
    loads=[]
    service=[]
    for group,case in json.loads(lock)['groups'].items():
        for block in ('main','repeat'):
            path=e/block/'raw'/group
            for p in 'AB':
                common=dict(group=group,block=block,provider=p)
                for mode,definition in case['cases'].items():
                    if mode=='duo':
                        continue
                    uid=p+'-F1-'+mode
                    trace=json.loads(raw(path/uid/'trace.json'))
                    spans=intervals(trace)
                    kernel_ns,fn=spans['kernel'][0]
                    check(len(spans['SharpYuvConvert'])==len(definition['sequence']),'F1 sequence')
                    for i,(number,warm,_) in enumerate(definition['sequence']):
                        sample=('scan1','scan2','scan3','kodim01')[number]
                        a,z=spans['SharpYuvConvert'][i]
                        x,y=spans['SharpYuvConvertWithOptions'][i]
                        check(a<=x<=y<=z,'delegated span')
                        if not i:
                            check(x<=kernel_ns<=y,'first kernel position')
                        if spans['WebPEncode']:
                            lo,hi=spans['WebPEncode'][i]
                            check(lo<=a<=z<=hi,'encode span')
                            pre,post=a-lo,hi-z
                        else:
                            pre=post=None
                        cpu.append(dict(**common,run=uid,mode=mode,sample=sample,index=i,warm=warm,
                            convert_ns=z-a,options_ns=y-x,wrapper_ns=z-a-(y-x),
                            before_convert_ns=pre,after_convert_ns=post,first_kernel=fn if not i else '',
                            pre_kernel_ns=None if i else kernel_ns-x,post_kernel_ns=None if i else y-kernel_ns))
                    for n in range(6):
                        run='p%02d%s-F3-%s'%(n,'left' if p=='A' else 'right',mode)
                        folder=path/run
                        check(json.loads(raw(path/(run.rsplit('-',1)[0]+'.json')))['provider']==p,'provider')
                        if mode in ('scan1','scan2','scan3','kodim01'):
                            stat=json.loads(raw(folder/'clock.log').splitlines()[-1])
                            (start,mapping,rest,end),files=kernel_segments(raw(folder/'maps.bin'),stat)
                            loads.append(dict(**common,run=run,pair=n,sample=mode,total_ns=stat['end']-stat['start'],
                                release_to_exec_ns=start,exec_to_last_map_ns=mapping,last_map_to_exit_ns=rest,
                                exit_to_wait_ns=end,libgcc=int('libgcc_s.so.1' in files),images=' '.join(files)))
                        else:
                            rows=[json.loads(line) for line in raw(folder/'stdout').splitlines()]
                            first=rows[0]['end']-rows[0]['start']
                            warm=median(r['end']-r['start'] for r in rows if r['sample']==0 and not r['warm'])
                            service.append(dict(**common,run=run,pair=n,mode=mode,sample='scan1',
                                first_ns=first,warm_ns=warm,first_minus_warm_ns=first-warm))
    check(len(loads)==384 and len(cpu)==1120 and len(service)==576,'coverage')
    dest.mkdir()
    for name,rows in [('cpu',cpu),('loader',loads),('cold',service)]:
        save(dest,name,rows)
    receipt=dict(raw=key,script=sha(Path(__file__).read_bytes()),python=sys.version,
        files={p.name:sha(p.read_bytes()) for p in dest.glob('*.csv')})
    (dest/'drilldown.json').write_text(json.dumps(receipt,sort_keys=True)+'\n')


if __name__=='__main__':
    analyze(*(Path(arg).resolve() for arg in sys.argv[1:]))

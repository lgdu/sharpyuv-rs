# SPDX-License-Identifier: BSD-3-Clause
"""Archive each request exactly once. Compare before coalescing identical payloads."""
import ctypes
import json
from pathlib import Path
import shutil
import sys
from planes import need
from roster import HOSTS,decode,sha
from screen import read

def put(f,data):
    with f.open('x') as out:
        json.dump(data,out,sort_keys=True,separators=(',',':'))
        out.write('\n')

def blob(e,data):
    key=sha(data)
    path=e/'blobs'/key
    if path.exists():
        need(path.read_bytes()==data,'blob collision')
    else:
        path.write_bytes(data)
    return [key,len(data)]

def fetch(e,ref):
    key,length=ref
    path=e/'blobs'/key
    data=path.read_bytes()
    need(len(data)==length and sha(data)==key,'payload identity')
    return data

def raw_stream(t):
    argv=t['argv']
    return Path(t['exe']).name=='cwebp' or argv[1] in ('rgb','rgba','encode')

def pixels(decoder,raw):
    width,height=ctypes.c_int(),ctypes.c_int()
    need(decoder.WebPGetInfo(raw,len(raw),ctypes.byref(width),ctypes.byref(height))==1,'WebP info')
    return width.value,height.value,decode(raw,width.value,height.value,decoder)

def collect(e,source,label,decoder):
    run=source/label
    data=run/'results'
    dest=e/'raw'/label
    dest.mkdir(parents=True)
    for f in ('jobs.json','vm.json'):
        shutil.copyfile(run/f,dest/f)
    log=source/(label+'.log')
    need('Matrix exit=0' in log.read_text(errors='replace'),'VM failure '+label)
    shutil.copyfile(log,dest/'console.log')
    for f in data.iterdir():
        if f.is_file():
            shutil.copyfile(f,dest/f.name)
            continue
        need({p.name for p in f.iterdir()}=={'trace.json','stdout','stderr','output'},'raw files')
        sub=dest/f.name
        sub.mkdir()
        for name in ['trace.json','stdout','stderr']:
            shutil.copyfile(f/name,sub/name)
        t=read(sub/'trace.json')
        raw=(f/'output').read_bytes()
        receipt=dict(id=t['id'],pid=t['pid'],ticks=t['ticks'],exe=t['exe'],argv=t['argv'],
                     trace=sha((sub/'trace.json').read_bytes()),stdout=sha((sub/'stdout').read_bytes()),
                     output=blob(e,raw))
        if raw_stream(t):
            w,h,rgba=pixels(decoder,raw)
            receipt.update(width=w,height=h,rgba=blob(e,rgba))
        put(sub/'receipt.json',receipt)
    print(label,'captured',len(list(dest.glob('*/receipt.json'))),flush=True)

if __name__=='__main__':
    e,source=map(Path,sys.argv[1:3])
    (e/'blobs').mkdir(exist_ok=True)
    decoder=ctypes.CDLL(str((e/'decoder.so').resolve()))
    labels=sys.argv[3:] or [a+'-'+g for a in HOSTS for g in ('D1','D2','S1')]
    for label in labels:
        collect(e,source,label,decoder)

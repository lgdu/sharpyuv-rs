# SPDX-License-Identifier: BSD-3-Clause
"""Reconstruct rows from observations, never from scheduled jobs or a prior report."""
from collections import Counter
import json
from pathlib import Path
import struct
import zlib
from archive import fetch
from planes import need,split
from roster import HOSTS,sha
from screen import read

def input_checks(e,lock):
    """Read back each exact lossless PNG and compare all four channels."""
    samples=read(e/'samples.json')
    for name,s in samples.items():
        if s['group']=='log':
            data=(e/'inputs'/f'{name}.rgb12').read_bytes()
            need(len(data)==129*81*6 and s['rgb12']==sha(data),'12-bit input')
            continue
        w,h=s['width'],s['height']
        pixels=(e/'inputs'/f'{name}.rgba').read_bytes()
        encoded=(e/'inputs'/f'{name}.png').read_bytes()
        need(sha(pixels)==s['rgba'] and len(pixels)==w*h*4 and sha(encoded)==s['png'],'fixture hash')
        need(encoded[:8]==b'\x89PNG\r\n\x1a\n' and encoded[12:16]==b'IHDR'
             and struct.unpack('>IIBBBBB',encoded[16:29])==(w,h,8,6,0,0,0),'PNG header')
        length=int.from_bytes(encoded[33:37],'big')
        need(encoded[37:41]==b'IDAT' and encoded[49+length:53+length]==b'IEND','PNG layout')
        data=zlib.decompress(encoded[41:41+length])
        need(data==b''.join(b'\0'+pixels[i:i+w*4] for i in range(0,len(pixels),w*4)),'different PNG pixels')
        if name in lock['photos']:
            row=lock['photos'][name]
            src=e/'photos'/(name+('.webp' if name.startswith('gallery') else '.png'))
            need(row['source']==sha(src.read_bytes()) and row['url']==src.with_suffix('.url').read_text(),
                 'photo source')
            rgb=bytearray(w*h*3)
            for k in range(3):
                rgb[k::3]=pixels[k::4]
            need(sha(rgb)==row['rgb'] and sha(f'P6\n{w} {h}\n255\n'.encode()+rgb)==row['ppm']
                 and pixels[3::4]==b'\xff'*(w*h),'normalized photo')
    return samples

def associate(t,receipt,folder):
    need(receipt['id']==t['id']==folder.name and receipt['pid']==t['pid'] and receipt['ticks']==t['ticks']
         and receipt['exe']==t['exe'] and receipt['argv']==t['argv']
         and receipt['trace']==sha((folder/'trace.json').read_bytes())
         and receipt['stdout']==sha((folder/'stdout').read_bytes())
         and t['argv'][-1]==t['cwd']+'/out/'+folder.name,'request association')

def cli(args):
    need(args[:2]==['-quiet','-q'] and args[3]=='-m' and args[-2]=='-o','cwebp options')
    flags=args[5:-3]
    q,m=int(args[2]),int(args[4])
    need(set(flags)<={'-sharp_yuv','-exact','-mt','-noasm'} and len(set(flags))==len(flags),
         'unexpected flag')
    changes=[v[1:] for v in flags if v!='-sharp_yuv']
    if q!=75:
        changes.append('q'+str(q))
    if m!=4:
        changes.append('m'+str(m))
    if '-sharp_yuv' not in flags:
        changes.append('off')
    need(len(changes)<=1,'multiple configuration changes')
    return (changes or ['main'])[0],dict(quality=q,method=m,threads=int('-mt' in flags),
            exact=int('-exact' in flags),sharp=int('-sharp_yuv' in flags),preprocessing=0,lossless=0)

def chunks(raw,lossless):
    pos=12
    tags=[]
    while pos<len(raw):
        need(pos+8<=len(raw),'short RIFF chunk')
        name=raw[pos:pos+4]
        n=int.from_bytes(raw[pos+4:pos+8],'little')
        need(name in (b'VP8X',b'ALPH',b'VP8 ',b'VP8L') and n>0,'metadata or empty chunk')
        tags.append(name)
        pos+=8+n+(n%2)
    need(pos==len(raw) and [k for k in tags if k in (b'VP8 ',b'VP8L')]==
         [b'VP8L' if lossless else b'VP8 '],'single frame loss mode')


def facts(e,folder,t,snapshot,samples,b,arch,grade,repeats):
    """Recover the input and parameters from argv, writer, file content and installation snapshot."""
    receipt=read(folder/'receipt.json')
    associate(t,receipt,folder)
    raw=fetch(e,receipt['output'])
    need(raw and t['exit']==0,'invalid output')
    args=t['argv'][1:]
    who=Path(t['exe']).name
    base=dict(quality=75,method=4,threads=0,exact=0,sharp=1,preprocessing=0,lossless=0)
    if who=='cwebp':
        entry='cwebp'
        client={}
        config,params=cli(args)
        path=args[-3]
    else:
        entry,config,width,height,path,dest=args
        client=read(folder/'stdout')
        need(client['result']==1 and client['bytes']==len(raw),'client status')
        if who=='direct':
            need(client['entry']==entry and entry in ('convert','options'),'direct request')
            params=base
        elif entry in ('rgb','rgba'):
            need(who=='webp' and client['writer'],'convenience writer')
            params=dict(base,sharp=0)
        else:
            need(who=='webp' and entry in ('explicit','encode') and client['mode']==config
                 and client['error']==0 and client['argb']==int(config!='ready') and client['pixels']
                 and bool(client['writer'])==(entry=='encode'),'fresh picture or writer')
            params={k:client[k] for k in base}
    file=Path(path)
    name=file.stem
    s=samples[name]
    w,h=s['width'],s['height']
    if who!='cwebp':
        need((int(width),int(height))==(w,h),'client dimensions')
        if 'width' in client:
            need((client['width'],client['height'])==(w,h),'picture dimensions')
    need(path==t['cwd']+'/inputs/'+file.name,'input path')
    digest=snapshot['before'][path]['sha256']
    need(digest==s[file.suffix[1:]],'input identity')
    pixels=s.get('rgba',s.get('rgb12'))
    stage,phase,idx=folder.name.split('-')
    static=grade=='S1'
    if static:
        provider,=[p for p in ('A','B') if b[p][who]['sha256']==t['maps']['files'][t['exe']]['sha256']]
    else:
        lib=b['A']['sharp']['path']
        provider,=[p for p in ('A','B') if b[p]['sharp']['sha256']==t['maps']['files'][lib]['sha256']]
    params.update(metadata='none',matrix={'bt601':'601Limited','bt709':'709Limited','log':'601Full12',
                  'logwide':'601Full12'}.get(config,'WebP'),depth=client.get('depth',8),
                  transfer={13:'sRGB',9:'Log100'}[client.get('transfer',13)])
    what='WebP'
    if who=='direct':
        what='YUV'
    if entry=='explicit':
        what='YUVA' if client['planes'][6] else 'YUV'
    serial=(stage,phase,name,entry,config)
    repeats[serial]+=1
    row=dict(sample=name,arch=arch,grade=grade,environment=HOSTS[arch],width=w,height=h,group=s['group'],
             entry=entry,config=config,params=params,consumer=who,input=file.name,digest=digest,
             pixels=pixels,output=what,provider=provider,phase=phase,repeat=repeats[serial],
             scope='rollback' if stage=='rollback' else 'formal')
    if what=='WebP':
        need(len(raw)>=20 and raw[:4]==b'RIFF' and raw[8:12]==b'WEBP'
             and int.from_bytes(raw[4:8],'little')+8==len(raw),'invalid RIFF')
        chunks(raw,params['lossless'])
        need((receipt['width'],receipt['height'])==(w,h) and receipt['rgba'][1]==w*h*4,'decode dimensions')
    else:
        planes=split(row,raw)
        if 'A' in planes:
            need(planes['A'][2]==(e/'inputs'/file.name).read_bytes()[3::4],'alpha extraction')
    return row,client,receipt

def observed(e,arch,grade,b,samples):
    run=e/'raw'/(arch+'-'+grade)
    rows={}
    if not run.is_dir():
        return rows
    repeats=Counter()
    snapshots={f.stem:read(f) for f in run.glob('*-F?.json')}
    for folder in sorted(run.iterdir()):
        if not folder.is_dir():
            continue
        t=read(folder/'trace.json')
        snap=snapshots[folder.name.rsplit('-',1)[0]]
        row,_,_=facts(e,folder,t,snap,samples,b,arch,grade,repeats)
        rows[folder.name]=row
    return rows

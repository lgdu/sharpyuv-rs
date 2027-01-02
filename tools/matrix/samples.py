# SPDX-License-Identifier: BSD-3-Clause
"""Prepare immutable fixtures before scheduling either provider."""
import csv
import json
from pathlib import Path
import struct
import sys
from roster import sha, png

def generate(e, d1):
    catalog = {}
    def add(name, w, h, data, group):
        assert name not in catalog
        deep = group == 'log'
        assert len(data) == (6 if deep else 4)*w*h
        entry = dict(width=w,height=h,group=group)
        for ext in (['rgb12'] if deep else ['rgba','png']):
            path = e/'inputs'/(name+'.'+ext)
            value = png(w,h,data) if ext == 'png' else data
            if path.exists():
                assert path.read_bytes() == value
            else:
                path.write_bytes(value)
            entry[ext] = sha(value)
        catalog[name] = entry
    for name,w,h in [('5x5',5,5), ('4x2',4,2)]:
        add(name,w,h,(d1/'upstream'/(name+'.rgba')).read_bytes(),'smoke' if w==5 else 'edge')
    names = [('gallery1',550,368),('gallery5',1024,752)]
    for row in csv.DictReader((e/'refs/kodak.csv').open()):
        names.append((row['name'],int(row['width']),int(row['height'])))
    for name,w,h in names:
        add(name,w,h,(e/'inputs'/(name+'.rgba')).read_bytes(),'photo')
    def raster(w,h,fn):
        return bytes(n for y in range(h) for x in range(w) for n in fn(x,y))
    def edge(x,y):
        return ((255,8,4,255) if x==32 or y==16 else (7,36,202,255))
    for w,h in [(1,1),(3,17),(17,3),(4,4),(4,5),(5,4),(15,15),(16,17),(17,17),(31,31),(32,33),(33,33)]:
        add(f'{w}x{h}',w,h,raster(w,h,lambda x,y:((x*122+y*71)%256,(x*83+y*39)%256,(x+y*227)%256,255)),'edge')
    add('line',33,17,raster(33,17,edge),'edge')
    add('copy',34,18,raster(34,18,lambda x,y:edge(min(x,32),min(y,16))),'pad')
    add('wrong',34,18,raster(34,18,lambda x,y: edge(x,y) if x<33 and y<17 else (0,255,0,255)),'pad')
    add('solid',7,9,bytes((128,127,16,255))*63,'edge')
    for name,col in [('stripes',(127,127,127,255)),('redblue',(0,0,255,255))]:
        add(name,65,49,raster(65,49,lambda x,y: col if (x//(1 if name=='stripes' else 3)+y//7)%2 else (255,0,0,255)),'frequency')
    add('large',513,257,raster(513,257,lambda x,y: (255,0,0,255) if (x+y)%3 else (99,99,99,255)),'edge')
    for name in ['gradient','alpha','clear','hidden','hidden2']:
        def pixel(x,y):
            a = dict(gradient=x*255//32,alpha=[0,1,127,128,254,255][x%6],clear=0,
                     hidden=0 if x%2==0 else 255,hidden2=0 if x%2==0 else 255)[name]
            if a == 0 and name == 'hidden2':
                return (255,3,0,0)
            return ((x*29+y*11)%256,(y*31+x*97)%256,(x*77-y*31)%256,a)
        add(name,33,19,raster(33,19,pixel),'alpha')
    for row in csv.reader((e/'diagnostic/x86_64/stats.csv').open()):
        name,w,h=row[0],int(row[5]),int(row[6])
        data=(e/'diagnostic/x86_64'/(name+'.rgba')).read_bytes()
        assert data == (e/'diagnostic/aarch64'/(name+'.rgba')).read_bytes()
        add(name,w,h,data,'rescan')
    seed = 2733594321
    pixels = bytearray()
    for _ in range(129*81*3):
        seed ^= (seed<<13)&0xffffffff
        seed ^= seed>>17
        seed ^= (seed<<5)&0xffffffff
        pixels += struct.pack('<H',0 if seed&1 else 4095)
    add('log100',129,81,pixels,'log')
    (e/'samples.json').write_text(json.dumps(catalog,indent=2)+'\n')

if __name__=='__main__':
    generate(*map(Path,sys.argv[1:]))

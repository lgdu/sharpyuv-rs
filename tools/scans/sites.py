# SPDX-License-Identifier: BSD-3-Clause
"""Only the six reviewed P1 ELF files. An unrecognised call instruction is fatal."""
import struct
from pathlib import Path
import hashlib
import json

ARCHES = ('x86_64','aarch64')
GRADES = ('D1','D2','S1')
DSO = 'libsharpyuv.so.0.1.2'
NAMES = dict(predict='predict', prepare='Pipeline::prepare', **{'import':'Work::import'},
             emit='write_rows', end='choose')
# Reviewed instruction offsets within argb8, then the preview prepare within sample.
OFFSETS = dict(x86_64=(0x2a4,0x3db,0x488,0x820,0x8b4,0xda),
               aarch64=(0x184,0x250,0x2d0,0x4ec,0x534,0xcc))
PARENT='9bfbc46972007eeed8fdd0363b373130293b234841695ffc855f8ace344e9e00'
RECEIPT='c6e05ac0d20d8dd768d47f341bdf5f05095d753cd4f7013dabe4170d9c173ca6'


def need(test,reason):
    if not test:
        raise ValueError(reason)


def sha(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def put(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('x') as f:
        json.dump(value,f,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False)
        f.write('\n')


def locate(e,arch,key):
    d=e/arch
    item=read(d/'build.json')['B'][key]
    f=d/'B'/(DSO if key=='sharp' else key)
    data=f.read_bytes()
    arm=arch=='aarch64'
    need(sha(f)==item['sha256'] and data[:6]==b'\x7fELF\x02\x01'
         and int.from_bytes(data[18:20],'little')==(183 if arm else 62),'ELF image')
    # Resolve file-backed executable ranges and all R_X86_64_RELATIVE slots.
    ph,sh=struct.unpack_from('<2Q',data,32)
    ps,pn,ss,sn=struct.unpack_from('<4H',data,54)
    code=[]
    rel={}
    for i in range(pn):
        typ,flags,off,va,_,size=struct.unpack_from('<II4Q',data,ph+i*ps)
        if typ==1 and flags & 1:
            code.append((off,va,size))
    for i in range(sn):
        _,typ,_,_,off,size=struct.unpack_from('<II4Q',data,sh+i*ss)
        if typ==4 and not arm:
            for slot,kind,dest in struct.iter_unpack('<QQq',data[off:off+size]):
                if kind==8:
                    rel[slot]=dest

    def offset(pc):
        result,=[off+pc-va for off,va,n in code if va<=pc<va+n]
        return result

    def symbol(name):
        rows=(d/'B'/(f.name+'.nm')).read_text().splitlines()
        val,=[int(line.split()[0],16) for line in rows if line.split(maxsplit=2)[-1]==name]
        return val

    def call(pc,target):
        pos=offset(pc)
        slot=None
        if arm:
            insn,=struct.unpack_from('<I',data,pos)
            need(insn>>26==37,'expected BL')
            dest=pc+(((insn & 0x3ffffff)^0x2000000)-0x2000000)*4
            size=4
        elif data[pos]==0xe8:
            size=5
            dest=pc+size+struct.unpack_from('<i',data,pos+1)[0]
        else:
            need(data[pos:pos+2]==b'\xff\x15','expected indirect call')
            size=6
            slot=pc+size+struct.unpack_from('<i',data,pos+2)[0]
            dest=rel[slot]
        need(dest==target,'wrong branch target')
        n=4 if arm else 6
        return dict(pc=pc,following=pc+size,slot=slot,origin=data[pos+size-n:pos+size].hex())

    engine='sharpyuv::engine::'
    root=symbol('sharpyuv_c::argb8')
    preview=symbol(engine+'sample')
    sites=[]
    for (name,func),delta in zip(NAMES.items(),OFFSETS[arch]):
        va=symbol(engine+func)
        pos=offset(va)
        spec=dict(fn='scan.'+name,va=va,offset=pos,path=item['path'],symbol=engine+func,
                  entry=data[pos:pos+8].hex(),full=call(root+delta,va))
        if name=='prepare':
            spec['preview']=call(preview+OFFSETS[arch][-1],va)
        sites.append(spec)
    return dict(sha256=sha(f),argb8=root,sample=preview,code=code,sites=sites)

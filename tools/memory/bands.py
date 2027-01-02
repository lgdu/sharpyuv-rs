#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Re-use the two independent regression rlibs, never the SDK, for Stats."""
import hashlib
from pathlib import Path
import shutil
import subprocess
import sys
import time
import zlib
from measure import digest, files, read, save, need, WORK, QEMU

HERE = Path(__file__).resolve().parent
CASES = [3,4,5,6,7,*range(8,17)]


def main(e):
    root = e/'bands'
    root.mkdir()
    shutil.copyfile(HERE/'bands.rs',root/'bands.rs')
    shutil.copyfile(HERE/'bands.py',root/'bands.py')
    rustc = shutil.which('rustc')
    builds = {}
    for arch in ('x86_64','aarch64'):
        arm = arch=='aarch64'
        lib = e/'regression'/('arm' if arm else '')/'libsharpyuv.rlib'
        need(digest(lib) in (e/'regression/log').read_text(),'diagnostic input')
        cmd = [rustc,'--edition=2024','-Dwarnings','-O','--target='+arch+'-unknown-linux-gnu']
        if arm:
            cmd.append('-Clinker='+str(WORK/'arch/armcc'))
        cmd += ['--extern','sharpyuv='+str(lib),'bands.rs','-o',arch]
        r = subprocess.run(cmd,cwd=root,check=True,capture_output=True)
        builds[arch] = dict(argv=cmd,lib=digest(lib),status=r.returncode,stderr=r.stderr.decode())
    save(root/'freeze.json',dict(files=files(root),builds=builds,compiler=digest(rustc),cases=CASES,
         time=time.time_ns(),version=subprocess.check_output([rustc,'-Vv'],text=True)))
    for arch in builds:
        out = root/(arch+'-stats')
        out.mkdir()
        prefix = [] if arch=='x86_64' else [str(QEMU),'-cpu','cortex-a72','-L',str(WORK/'arch/guest'),'-U','LD_LIBRARY_PATH']
        for i in CASES:
            key = f'{i:02}-direct'
            folder = e/'height/P1' if arch=='aarch64' and i>=8 else e/arch/'P1/runs'
            ref = read(folder/(key+'.json'))
            data = zlib.decompress((e/'blobs'/ref['input'][0]).read_bytes())
            args = [*prefix,str(root/arch),*ref['argv'][-6:-3]]
            start = time.time_ns()
            r = subprocess.run(args,input=data,capture_output=True,check=True)
            end = time.time_ns()
            (out/(key+'.stats')).write_bytes(r.stderr)
            size = ref['output'][0][1]
            need(len(r.stdout)%size==0,'partial sweep')
            parts = []
            for k in range(len(r.stdout)//size):
                raw = r.stdout[k*size:(k+1)*size]
                h = hashlib.sha256(raw).hexdigest()
                parts.append(h)
                if h!=ref['output'][0][0]:
                    (out/f'{key}-{k}.zlib').write_bytes(zlib.compress(raw))
            need(parts[-1]==ref['output'][0][0],'diagnostic output')
            save(out/(key+'.json'),dict(argv=args,start=start,end=end,status=r.returncode,input=ref['input'],
                                        output=parts,bytes=size))
            print(arch,key,r.stderr.decode().strip(),flush=True)


if __name__=='__main__':
    main(Path(sys.argv[1]).resolve())

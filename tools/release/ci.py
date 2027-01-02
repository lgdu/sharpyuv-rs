#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Install a pinned channel and build only C consumers. Run on a native Linux node."""
import csv
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE),str(HERE.parent)]
from sdk_gate import SO, AR, PINS, package, require, read, write
from c_grid import verify, CASES


def sha(f):
    return hashlib.sha256(f.read_bytes()).hexdigest()


PKG = os.getenv('PKG_CONFIG','pkg-config')


def run(path, cmd, **extra):
    env = dict(PATH='/usr/bin:/bin',LC_ALL='C',**extra)
    args = list(map(str,cmd))
    result = subprocess.run(args,env=env,capture_output=True)
    path.with_suffix('.out').write_bytes(result.stdout)
    path.with_suffix('.err').write_bytes(result.stderr)
    write(path.with_suffix('.json'),dict(argv=args,env=env,status=result.returncode))
    result.check_returncode()
    return result.stdout.decode() if args[0] in (PKG,'readelf') else result.stdout


def main(channel, arch, dest):
    require(os.uname().sysname=='Linux' and os.uname().machine==arch,'native architecture')
    caps = Path('/proc/cpuinfo').read_text()
    require(('avx2' if arch=='x86_64' else 'asimd') in caps.split(),'CPU feature')
    pins = dict(line.split()[::-1] for line in (HERE/'channels.sha256').read_text().splitlines())
    require(sha(channel)==pins['linux-'+arch+'.tar.gz'],'wrong channel')
    dest.mkdir()
    work = dest/'input'
    work.mkdir()
    # The outer transport and the original embedded SDK are separately pinned.
    with tarfile.open(channel) as bundle:
        bundle.extractall(work,filter='data')
    d = work/'candidate'
    build, sdk, record = PINS[arch]
    require(sha(d/'build.json')==record and sha(d/'sdk.tar.gz')==sdk,'package authority')
    b = package.verify_build(d)
    require(b['target']==arch+'-unknown-linux-gnu' and b['build_id']==build and not b['baseline'],'target')
    with tarfile.open(d/'sdk.tar.gz') as bundle:
        bundle.extractall(d,filter='data')
    pkg = package.verify(d)
    src = HERE.parent/'c_client.c'
    original, rust = work/'A',d/'sdk/lib'
    exe = dest/'records'
    exe.mkdir()
    for lib in (SO,AR):
        require(sha(original/lib)==pkg['upstream'][lib],'reference '+lib)
    require(sha(src)=='766c1c487d4a4530eba981a4878049484ef54533f60690d12df8b364863b6827','client')
    tools = {}
    for name in ['cc','ld','readelf',PKG]:
        program = shutil.which(name,path='/usr/bin:/bin')
        require(program is not None,'missing '+name)
        tools[program] = sha(Path(program))
    pc_env = dict(PKG_CONFIG_LIBDIR=str(rust/'pkgconfig'))
    if 'PKGCONF_LIB' in os.environ:
        libdir = Path(os.environ['PKGCONF_LIB'])
        pc_env['LD_LIBRARY_PATH'] = str(libdir)
        tools[str(libdir/'libpkgconf.so.3')] = sha(libdir/'libpkgconf.so.3')
    write(exe/'before.json',dict(arch=arch,uname=list(os.uname()),cpu=caps,tools=tools,
          sdk=sdk,build=build,source=sha(src),python=sys.version,interpreter=sha(Path(sys.executable)),
          policy='1152 x assertions x link formats x A/B/A',cases=CASES))
    def query(name, *opts):
        return run(exe/name,[PKG,*opts,'libsharpyuv'],**pc_env).split()
    include = query('includes','--cflags')
    shared = query('shared','--libs')
    static = query('static','--static','--libs')
    installed = work/'live'
    installed.mkdir()
    results = {}
    for flag in (0,1):
        tag = 'mode'+str(flag)
        obj = exe/(tag+'.o')
        run(exe/(tag+'-compile'),['cc','-std=c11','-Wall','-Wextra','-Werror','-O2',
                                 '-DNDEBUG' if flag else '-UNDEBUG',*include,'-c',src,'-o',obj])
        app = exe/tag
        run(exe/(tag+'-link'),['cc',obj,*shared,'-o',app])
        require('[libsharpyuv.so.0]' in run(exe/(tag+'-elf'),['readelf','-d',app]),'SONAME')
        frozen = sha(app)
        for side,lib in [('A',original),('B',rust)]:
            name = tag+'-'+side
            flags = [str(lib/AR) if x=='-lsharpyuv' else x for x in static if not x.startswith('-L')]
            link = exe/(name+'.map')
            run(exe/(name+'-link'),['cc',obj,*flags,'-Wl,-Map='+str(link),'-o',exe/name])
            require(str(lib/AR)+'(' in link.read_text() and '[libsharpyuv.so' not in
                    run(exe/(name+'-elf'),['readelf','-d',exe/name]),'static source')
        for stage,lib in [('A',original),('B',rust),('rollback',original)]:
            for file in (SO,'libsharpyuv.so.0','libsharpyuv.so'):
                item = installed/'incoming'
                shutil.copy(lib/file,item,follow_symlinks=False)
                item.replace(installed/file)
            require(sha(installed/SO)==sha(lib/SO) and
                    (installed/'libsharpyuv.so').resolve()==installed/SO,'active library')
            for kind in ('shared','static'):
                name = '-'.join([tag,stage,kind])
                binary = app if kind=='shared' else exe/(tag+('-B' if stage=='B' else '-A'))
                env = dict(LD_DEBUG='bindings', LD_LIBRARY_PATH=str(installed)) if kind=='shared' else {}
                events = exe/(name+'.csv')
                payload = run(exe/name,[binary,events],**env)
                if kind=='shared':
                    log = (exe/(name+'.err')).read_text().splitlines()
                    require(sha(app)==frozen and any(str(app)+' [0] to '+str(installed/'libsharpyuv.so.0')+
                            ' [0]' in s and 'SharpYuvConvert' in s for s in log),'binding')
                with events.open() as f:
                    rows = csv.reader(f)
                    require(next(rows)==['ndebug',str(flag)],'assertion')
                    counts = verify(list(rows),payload)
                results[name] = dict(sha256=sha(exe/(name+'.out')),exe=sha(binary),
                        provider=sha(lib/(SO if kind=='shared' else AR)),counts=counts)
    require(len({v['sha256'] for v in results.values()})==1,'A/B/A output')
    write(exe/'result.json',dict(sdk=sdk,arch=arch,records=results,default_switch=False))
    print(arch,'native SDK grid and rollback',sdk,sha(exe/'result.json'))


if __name__=='__main__':
    main(Path(sys.argv[1]).resolve(),sys.argv[2],Path(sys.argv[3]).resolve())

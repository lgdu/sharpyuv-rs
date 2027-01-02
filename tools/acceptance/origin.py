# SPDX-License-Identifier: BSD-3-Clause
"""Rebuild source identities and check SDK bytes against external build records."""
import hashlib
import json
from pathlib import Path
import re
import shlex
import tarfile
from sequence import SHARP,WEB,sha,digest,read,need,reject,capture

OFFICIAL='e4ab7009bf0629fd11982d4c2aa83964cf244cffba7347ecd39019a9e38c4564'
LIBS={SHARP:'libsharpyuv_c.so','libsharpyuv.a':'libsharpyuv_c.a'}


def git_id(kind,raw):
    return hashlib.sha1(f'{kind} {len(raw)}\0'.encode()+raw).digest()


def tree_id(tree):
    parts=[]
    for key,obj in tree.items():
        directory=isinstance(obj,dict)
        name=key.encode()
        mode,ident=(b'40000',tree_id(obj)) if directory else obj
        parts.append((name+(b'/' if directory else b''),mode+b' '+name+b'\0'+ident))
    return git_id('tree',b''.join(segment for _,segment in sorted(parts)))


def source(d,b):
    commit=(d/'commit').read_bytes()
    need(git_id('commit',commit).hex()==b['commit'] and commit.splitlines()[0]==b'tree '+b['tree'].encode(),
         'candidate revision')
    tree={}
    files={}
    with tarfile.open(d/'source.tar') as archive:
        for member in archive:
            if member.isdir():
                continue
            need(member.isfile() and member.name not in files,'Rust source type')
            blob=archive.extractfile(member).read()
            files[member.name]=blob
            node=tree
            *dirs,key=member.name.split('/')
            for part in dirs:
                node=node.setdefault(part,{})
            node[key]=(b'100755' if member.mode & 0o111 else b'100644',git_id('blob',blob))
    need(tree_id(tree).hex()==b['tree'] and {k:sha(v) for k,v in files.items()}==b['files'],'Rust source tree')
    need(not any(k.endswith(('.so','.o','.rlib','.a')) or '/.cargo/' in '/'+k for k in files),'unapproved input')
    return files


def target(log,triple):
    calls={}
    for line in log.splitlines():
        if 'Running ' not in line or '--crate-name' not in line:
            continue
        args=shlex.split(line.split('Running '+chr(96),1)[1].rstrip(chr(96)))
        if '--target' not in args:
            continue
        name=args[args.index('--crate-name')+1]
        need(args[args.index('--target')+1]==triple and name not in calls,'unexpected Rust target')
        for arg in args:
            need(not re.match(r'^(?:-C|--codegen=)?(?:target-feature|target-cpu|llvm-args)=',arg),
                 'global CPU option on '+name)
        calls[name]=args
    need(set(calls)=={'sharpyuv','sharpyuv_c'} and 'native-static-libs:' in log and '-shared' in log,'compiler log')
    return calls


def upstream(official,root):
    need(digest(official)==OFFICIAL,'official package')
    files={}
    with tarfile.open(official) as tar:
        for m in tar:
            if m.isdir():
                continue
            key=str(Path(m.name).relative_to('libwebp-1.6.0'))
            need(key not in files and m.isfile(),'source archive')
            files[key]=[m.size,sha(tar.extractfile(m).read())]
    need(files==read(root/'upstream/source.json'),'official tree')
    for mode,flag in [('dynamic','ON'),('static','OFF')]:
        cache=(root/'upstream'/mode/'CMakeCache.txt').read_text()
        for key,value in [('CMAKE_BUILD_TYPE','Release'),('BUILD_SHARED_LIBS',flag),
                          ('WEBP_ENABLE_SIMD','ON'),('WEBP_BUILD_CWEBP','ON')]:
            need(re.search(r'^'+key+r':\w+='+value+'$',cache,re.M),'CMake '+key)
        installed=read(root/'upstream'/mode/'install.json')
        for k in ['lib/libwebp.a','lib/libsharpyuv.a'] if flag=='OFF' else ['lib/'+SHARP,'lib/'+WEB,'bin/cwebp']:
            need(digest(root/mode/k)==installed[k][1],'installed '+k)
    return files


def inside(bundle,build_id):
    files={}
    links={}
    with tarfile.open(bundle) as tar:
        for m in tar:
            if m.isdir():
                continue
            key=str(Path(m.name).relative_to('sdk'))
            need(key not in files and key not in links,'duplicate member')
            if m.issym():
                links[key]=m.linkname
            else:
                need(m.isfile(),'package member')
                files[key]=tar.extractfile(m).read()
    meta=json.loads(files.pop('manifest.json'))
    need(meta['build_id']==build_id and meta['provider'].startswith('sharpyuv-rs ') and
         meta['files']=={k:sha(v) for k,v in files.items()} and
         links=={'lib/'+k:v for k,v in meta['links'].items()}==
         {'lib/libsharpyuv.so':'libsharpyuv.so.0','lib/libsharpyuv.so.0':SHARP},'internal SDK manifest')
    return files


def external(files,b):
    for name,raw in LIBS.items():
        need(sha(files['lib/'+name])==b['raw'][raw],'external build mismatch '+name)


def dev(d,root,b,sdk):
    data=read(d/'dev.json')
    tests=data['log']
    need(data['links']=={'libsharpyuv.so':'libsharpyuv.so.0','libsharpyuv.so.0':SHARP},'wrong-file test links')
    need(data['sdk']==sdk and data['archive']==b['raw']['libsharpyuv_c.a'] and
         all(not v['status'] for k,v in tests.items() if k!='withdrawn'),'developer execution')
    targets=read(d/'cmake.json')
    need(len(targets)>=4 and all(h==digest(root/'dynamic'/k) for k,h in targets.items()),'upstream CMake targets')
    need('Requires.private: libsharpyuv' in (root/'dynamic/lib/pkgconfig/libwebp.pc').read_text() and
         tests['version']['stdout'].strip()=='1.6.0' and '-lsharpyuv' in tests['pc']['stdout']
         and '-lgcc_s' in tests['pc-static']['stdout'],'pkg-config')
    outputs=[]
    for name in ['shared','archive','imported','wrong']:
        rec=tests['wrong' if name=='wrong' else 'run-'+name]
        path,version,yuv=rec['stdout'].splitlines()
        need(version=='262146' and len(bytes.fromhex(yuv))==43 and rec['stderr'].strip()==path,'SDK smoke')
        outputs.append(yuv)
        expected=(digest(d/'archive') if name=='archive' else digest(root/'upstream'/SHARP) if name=='wrong'
                  else b['raw']['libsharpyuv_c.so'])
        need(rec['provider']==expected,'SDK loaded file')
        if name!='wrong':
            need(('Shared library: [libsharpyuv.so.0]' in tests['elf-'+name]['stdout'])==(name!='archive'),
                 'link kind')
    need(len(set(outputs))==1 and 'libsharpyuv.a(sharpyuv_c.' in (d/'static.map').read_text(),'SDK archive or YUV')
    withdrawn=tests['withdrawn']
    if withdrawn['status']==127:
        need('libsharpyuv.so.0' in withdrawn['stderr'],'missing runtime diagnostic')
        actual='missing SONAME'
    else:
        need(digest(d/'fallback.so')==withdrawn['provider']!=b['raw']['libsharpyuv_c.so'],'fallback identity')
        actual=withdrawn['stderr'].strip()
    need(tests['wrong']['provider']!=b['raw']['libsharpyuv_c.so'],'wrong file accepted')
    return dict(yuv=sha(bytes.fromhex(outputs[0])),withdrawn=actual,wrong='wrong file rejected',
                shared=tests['run-shared']['provider'],static=data['archive'],cmake=tests['run-imported']['provider'])


def review(e,root,a):
    d=e/'additional'/a
    actual=read(e/'additional/tools.json')
    frozen=read(e/'rules.json')
    need(actual['actual']==frozen['acquire'] and actual['rules']==digest(e/'rules.json')
         and frozen['time_ns']<actual['start']<actual['end'] and set(actual['versions'])==set(actual['actual']),
         'acquisition tools')
    c=root/'candidate'
    raw=c/'raw'
    b=read(c/'build.json')
    sdk=digest(c/'sdk.tar.gz')
    sel=read(root/'p1-selection.json' if (root/'p1-selection.json').exists() else root/'frozen/selection.json')
    need(b['build_id']==sel['build_id'] and sdk==sel['archive'] and digest(c/'build.json')==
         read(c/'package.json')['build_sha256'],'unbound SDK')
    files=source(d,b)
    official=upstream(e/'additional/upstream.tar.gz',root)
    env=b['env']
    meta=read(raw/'metadata.json')
    need(set(env)<={'CARGO_HOME','CARGO_INCREMENTAL','CARGO_TARGET_DIR','HOME','TMPDIR','LC_ALL','PATH',
                     'CARGO_TARGET_AARCH64_UNKNOWN_LINUX_GNU_LINKER'} and
         meta['workspace_root']==env['HOME']+'/src' and env['CARGO_TARGET_DIR']==meta['target_directory']==env['HOME']+'/target'
         and {p['manifest_path'] for p in meta['packages']}=={env['HOME']+'/src/'+n for n in ('Cargo.toml','capi/Cargo.toml')}
         and '--frozen' in b['command'] and '--release' in b['command'],'isolated Cargo metadata')
    log=(raw/'cargo.log').read_text()
    triple=a+'-unknown-linux-gnu'
    calls=target(log,triple)
    controls={}
    for name,flag in [('sharpyuv_c','-C target-feature=+avx2' if a=='x86_64' else '-C target-cpu=native'),
                      ('sharpyuv','-Ctarget-cpu=x86-64-v3' if a=='x86_64' else '-Ctarget-cpu=native')]:
        key='--crate-name '+name+' '
        controls[name]=reject('global CPU option on '+name,target,log.replace(key,key+flag+' ',1),triple)
    if a=='x86_64':
        need(b'#[target_feature(enable = "avx2")]' in files['src/kernels/avx2.rs'],'local specialization')
        controls['function_local']='accepted with baseline flags and measured dispatch'
    package=inside(c/'sdk.tar.gz',b['build_id'])
    external(package,b)
    for hdr in ['sharpyuv.h','sharpyuv_csp.h']:
        for base in ('include/sharpyuv/','include/webp/sharpyuv/'):
            need(sha(package[base+hdr])==official['sharpyuv/'+hdr][1],'SDK header')
    for name,artifact in LIBS.items():
        obj=b['artifacts'][artifact]
        need(set(obj['symbols'])==set(capture.API) and digest(raw/artifact)==obj['sha256']==
             digest(c/'sdk/lib'/name)==sha(package['lib/'+name]),'raw and unpacked identity')
        wrong=inside(d/(name+'.tar.gz'),b['build_id'])
        key='lib/'+name
        need(wrong[key]==(root/'upstream'/name).read_bytes() and {k for k in wrong if wrong[k]!=package[k]}=={key},
             'substitution precondition')
        why=reject('external build mismatch '+name,external,wrong,b)
        controls[name]=dict(internal='pass',external=why,member=sha(wrong[key]))
    need(b['artifacts']['libsharpyuv_c.so']['soname']=='libsharpyuv.so.0','SONAME')
    return dict(build_id=b['build_id'],sdk=sdk,tree=b['tree'],commit=b['commit'],source_files=len(files),
        lockfile=b['files']['Cargo.lock'],official=OFFICIAL,upstream_files=len(official),
        upstream_tree=digest(root/'upstream/source.json'),raw=b['raw'],symbols=sorted(capture.API),
        native=b['native'],target=b['target'],versions=b['versions'],compiler=calls,controls=controls,
        developer=dev(d,root,b,sdk),archives={p:digest(root/p/'lib/libsharpyuv.a') for p in ['static','candidate/sdk']},
        parent=digest(root/'seal.json'),shared=digest(root/'dynamic/lib'/WEB),libwebp=digest(root/'static/lib/libwebp.a'),
        cwebp=digest(root/'dynamic/bin/cwebp'),A=sel['original'],B=sel['candidate'])

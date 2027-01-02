# SPDX-License-Identifier: BSD-3-Clause
"""Seven gates per target, using only the current isolated reconstruction."""
from setup import ARCH,LIB,AR,SDK,PINS,read,digest,need,TOOLS
from pathlib import Path
import sys
sys.path.insert(0,str(TOOLS/'acceptance'))
import sequence
import combine
import cpureview
import origin
import package

WEB='libwebp.so.7.2.0'
GRADES=('D1','D2','S1')
GATES=('upstream','consumers','ABI_deployment','attribution','execution','results_errors','trust')


def origins(e):
    extra=e/'extra'
    parent=read(extra/'roots/x86_64/p1-manifest.json')
    for name in ('regression/log','regression/check.sh','regression/run.sh','candidate.json','commit','source.tar'):
        need(digest(e/'support'/name)==parent[name][1],'P1 test provenance '+name)
    log=(e/'support/regression/log').read_text()
    need('FAILED' not in log and 'aarch64-unknown-linux-gnu' in log and
         all(log.count(name+' ... ok')>=3 for name in ('c_layout_and_version_contract',
             'cold_start_repeated_init_and_policy_switches','argb_visible_samples_only_and_disjoint_output_rows')),
         'ABI and policy isolation')
    result={}
    for a in ARCH:
        d=extra/'roots'/a
        sdk=d/'candidate'
        package.verify(sdk)
        for file in sdk.rglob('*'):
            if file.is_file() and not file.is_symlink():
                key=a+'/P1/candidate/'+str(file.relative_to(sdk))
                need(digest(file)==parent[key][1],'package approval '+key)
        o=origin.review(extra,d,a)
        b=read(sdk/'build.json')
        need(o['sdk']==SDK[a] and b['commit']==read(e/'support/candidate.json')['commit']
             and o['target']==a+'-unknown-linux-gnu' and len(o['symbols'])==7 and
             o['upstream_files']==367 and not b['baseline'] and
             o['B']==o['raw']['libsharpyuv_c.so'] and o['archives']['candidate/sdk']==o['raw']['libsharpyuv_c.a'],
             'release identities')
        c=(d/'frozen/client.c').read_text()
        for key in ['sizeof(SharpYuvOptions) == 16','sizeof(SharpYuvColorSpace) == 16',
                    'sizeof(SharpYuvConversionMatrix) == 48','kSSE2 == 0','kNEON == 6','kAVX2 == 5']:
            need(key in c,'calibrator contract '+key)
        need(digest(e/'series'/a/'client.o')==digest(d/'upstream/client.o')
             and digest(e/'series'/a/'client')==digest(d/'upstream/client') and
             'client.o' in (d/'upstream/client.log').read_text(),'C ABI client')
        o['layout']=dict(client=digest(d/'frozen/client.c'),obj=digest(d/'upstream/client.o'),
              rust=b['files']['capi/src/tests.rs'],log=digest(e/'support/regression/log'))
        result[a]=o
    return result


def cold(e,series,ivy,deploy,grid):
    index=dict(trio=digest(e/'series/trio.rgba'),isa=digest(e/'extra/roots/x86_64/isa'),
               pixels={p.name:digest(p) for p in (e/'matrix/inputs').glob('*.rgba')})
    for name in ('matrix','grid','fault'):
        apps=('assertions','ndebug') if name=='grid' else ('direct','webp')
        index[name+'-x86_64']=dict(static={p:{k:digest(e/name/'x86_64'/p/k) for k in apps} for p in ('A','B')})
    machines={}
    for model,parsed in [('Haswell-noTSX',series),('IvyBridge',ivy)]:
        r=deploy['D1-'+model]
        need(deploy['D2-'+model]['isa']==r['isa'],'same CPU model')
        kernels={g:parsed['x86_64-'+g]['kernels']['B'] for g in GRADES}
        need(kernels['D1']==kernels['D2']==kernels['S1'],'CPU policy by grade')
        machines[model]=dict(isa=r['isa'],kernels={'D/B':kernels['D1'],'S/B':kernels['S1']})
    return cpureview.review(e/'series',index,machines,grid['groups']['x86_64-S1'])


def bind(e,a,o,matrix,grid,fault,static):
    b=read(e/'matrix'/a/'build.json')
    common=dict(archive=b['parent'],dynamic=o['parent'],**{k:o[k] for k in
                ('build_id','sdk','libwebp','shared','cwebp')})
    combine.shared(common,matrix['summary']['link'][a]['parents'])
    combine.shared(dict(common,commit=o['commit'],tree=o['tree']),fault['origins'][a])
    combine.shared(dict(m1=b['parent'],d1=o['parent'],**{k:o[k] for k in
                         ('commit','tree','target','sdk')}),grid['origins'][a])
    need(static['grade']=='S1' and len(static['controls'])==7 and
         all(k in o['controls'] for k in [LIB,AR,'sharpyuv','sharpyuv_c']),'static and origin controls')
    for name in ('matrix','fault','grid','series')+(('ivy',) if a=='x86_64' else ()):
        d=e/name/a
        info=read(d/'build.json')
        for p in ('A','B'):
            key='static' if p=='A' else 'candidate/sdk'
            need(digest(d/p/LIB)==o[p]==info[p]['sharp']['sha256'] and
                 digest(d/p/AR)==o['archives'][key]==info[p]['archive'],'cross-suite provider '+name)
        if name!='grid':
            need(info['webp_archive']==digest(d/'libwebp.a')==o['libwebp'] and
                 info['shared'][WEB]['sha256']==digest(d/WEB)==o['shared'],'libwebp '+name)
    return common


def review(e,out):
    def load(name):
        return read(out/name/'report.json')
    matrix,grid,fault,series,ivy,deploy,static,src=map(load,('matrix','grid','fault','series','ivy',
                                                                     'deployment','static','origin'))
    for groups in (matrix['summary']['groups'],grid['groups'],fault['groups'],series):
        combine.roster(groups)
    need(set(ivy)=={'x86_64-'+g for g in GRADES},'IvyBridge set')
    post=read(e/'matrix/postflight.json')
    need(post=={k:matrix['summary'][k] for k in ('expected','actual','omissions')} and
         post['expected']==post['actual']==read(e/'matrix/independent.json')['coverage']
         and not post['expected']['issues'] and len(post['expected']['groups'])==24,'three coverage passes')
    rules=read(e/'rules.json')
    controls=combine.tool_controls(e/'series',rules)
    cpu=cold(e,series,ivy,deploy,grid)
    groups={}
    for a in ARCH:
        o=src[a]
        common=bind(e,a,o,matrix,grid,fault,static[a])
        for g in GRADES:
            label=a+'-'+g
            dynamic=g!='S1'
            models=['Haswell-noTSX','IvyBridge'] if a=='x86_64' else ['cortex-a72']
            deployment={}
            if dynamic:
                for model in models:
                    key=g+'-'+model
                    r=deploy[key]
                    combine.shared(dict(archive=o['sdk'],build_id=o['build_id'],original=o['A'],
                                        candidate=o['B']),r['selection'])
                    need(r['codec']['cwebp']['sha256']==o['cwebp'] and r['codec'][WEB]['sha256']==o['shared']
                         and r['platform']==a and r['deployment']==g,'dynamic consumer '+key)
                    deployment[model]=dict(guest=r['runtime']['boot'],counts=r['counts'],glibc=r['runtime']['glibc'],
                        prefix=r['prefix'],environment=r['environment'],isolation=r['isolation'],
                        controls=r['checks'],additional=r['additional_mappings'])
            else:
                need(static[a]['clients']['webp']['links']['B']['link']==
                     matrix['summary']['link'][a]['maps']['B-webp'],'S1 formal file')
            m=combine.matrix_checks(matrix,a,g)
            c=combine.grid_checks(grid['groups'][label],dynamic)
            f=combine.fault_checks(fault,label,dynamic)
            trials=[r for r in fault['requests'] if r['group']==label and r['provider']=='B'
                    and r['mode']=='allocation' and r['id']==2]
            need({r['entry'] for r in trials}=={'convert','options','encode','explicit'} and len(trials)==4,
                 'four workspaces')
            for row in trials:
                combine.shared(dict(allocator=['pipeline','grow','__rust_alloc','__rdl_alloc','malloc'],
                    requested=72,malloc=0,returned_null=True,rust_vector=[1,2,72]),row['proof']['allocation'])
            s=series[label]
            need(s['wrong_phase']==('wrong SharpYUV' if dynamic else 'wrong executable'),'wrong provider')
            if a=='x86_64':
                need(ivy[label]['binary']==s['binary'] and ivy[label]['kernels']['B']=='Scalar'
                     and s['kernels']['B']=='AVX2','identical x86 programs')
            else:
                need(set(s['kernels'].values())=={'NEON'},'mandatory NEON')
            refs=[
                dict(component='origin',official=o['official'],tree=o['upstream_tree'],files=o['upstream_files']),
                dict(component='deployment' if dynamic else 'static',m1=common,mode=g,rollback=dynamic),
                dict(component='origin',target=o['target'],symbols=o['symbols'],cpus=models,
                     layout=o['layout'],dispatch=s['kernels'],point=m['contrasts']['point']),
                dict(component='matrix',commit=o['commit'],sdk=o['sdk'],build=o['build_id'],
                     provider=o['B'] if dynamic else o['archives']['candidate/sdk'],bindings=m['bindings']),
                dict(component='matrix,grid,series',expected=m['expected'],actual=m['actual'],grid=c['actual'],
                     series=s['phases'],cwebp=m['cwebp_controls'],hits=m['hits'],bypasses=m['bypasses']),
                dict(component='fault',pairs=m['compared'],failures=f['failures'],recoveries=f['recovered'],
                     rust=f['rust'],first_difference=None),
                dict(component='all',independent_roster=True,stable=m['stable'],wrong_phase=s['wrong_phase'],
                     controls='recomputed',replay='pending')]
            groups[label]=dict(models=models,glibc=read(e/'extra/roots'/a/'report.json')['platform'],
                gates={k:dict(status='pass' if i<6 else 'pending',evidence=refs[i]) for i,k in enumerate(GATES)},
                matrix=m,grid=c,fault=f,deployment=deployment,series=s['phases'],missing=[],duplicate=[],
                compatibility='pending',S2='unnecessary' if not dynamic else 'not applicable')
    combine.roster(groups)
    suites=('matrix','grid','fault','series','ivy','deployment','static','origin')
    components={k:digest(out/k/'report.json') for k in suites}
    need(len(components)==8,'component set')
    return dict(version=rules['version'],evidence=digest(e/'manifest.json'),rules=digest(e/'rules.json'),
        components=components,groups=groups,tools=controls,coverage=post,cpu=cpu,formal_scan_count=None,F3=None)

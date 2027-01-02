#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Read raw evidence only. No helper binaries, collection, network, cache or previous P1 verdict."""
import csv
import hashlib
import json
import os
from pathlib import Path
import sys
import zlib


def restrict(e):
    out = Path.cwd()
    if not (sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode and __debug__) or any(out.iterdir()):
        raise RuntimeError('start with -IBS in an empty directory')
    stdlib = Path(os.__file__).resolve().parent
    reports = {out/name for name in ('report.json','memory.csv','series.csv','grid.csv')}
    dependencies = {Path(s).resolve() for s in (sys.executable,'/usr/bin/tar','/usr/bin/zstd',
                    '/lib/x86_64-linux-gnu/libc.so.6','/lib64/ld-linux-x86-64.so.2','/lib/x86_64-linux-gnu/libm.so.6')}

    def audit(event,args):
        if event.startswith(('socket.','subprocess.','os.exec','os.spawn','os.fork','os.posix_spawn',
                             'os.system','os.remove','os.rename','os.link','os.symlink','os.mkdir','os.chmod')):
            raise RuntimeError(event)
        if event=='ctypes.dlopen' and args[0] and Path(args[0]).resolve()!=e/'smoke/decoder.so':
            raise RuntimeError('decoder')
        if event not in ('open','os.scandir','os.listdir') or isinstance(args[0],int):
            return
        f = Path(args[0] or '.').resolve()
        if event=='open' and args[2] & (os.O_WRONLY|os.O_RDWR|os.O_TRUNC|os.O_CREAT):
            if f in reports and args[2] & os.O_EXCL:
                return
            raise RuntimeError('write '+str(f))
        if not f.is_relative_to(e) and not f.is_relative_to(stdlib) and f not in dependencies:
            raise RuntimeError('read '+str(f))
    sys.addaudithook(audit)


def inventory(e):
    stamp = read(e/'seal.json')
    rules = read(e/'rules.json')
    need(stamp['version']==rules['version']==seal.RULE and stamp['manifest']==digest(e/'manifest.json')
         and stamp['rules']==digest(e/'rules.json') and rules['time_ns']<stamp['time_ns'],'seal')
    manifest = read(e/'manifest.json')
    links = {str(f.relative_to(e)):os.readlink(f) for f in e.rglob('*') if f.is_symlink()}
    need(links==stamp['links'] and len(links)==4 and all((e/k).resolve().is_relative_to(e) for k in links),
         'SDK links')
    need(not any(f.stat().st_mode & 0o222 for f in e.rglob('*') if f.is_file()),'writable evidence')
    actual = files(e)
    del actual['manifest.json'],actual['seal.json']
    need(manifest==actual and len(actual)==stamp['files']
         and sum(r[0] for r in actual.values())==stamp['bytes'],'file inventory')
    for key,lock in rules['locked'].items():
        if isinstance(lock,dict):
            need(lock==files(e/key),'tool tree '+key)
        else:
            need(actual[key][1]==lock,'frozen file '+key)
    for tool,value in rules['tools'].items():
        need(digest(tool)==value,'replay tool '+tool)
    need(rules['python']==sys.version==read(e/'smoke/freeze.json')['python']
         and rules['groups']==seal.GROUPS and rules['decoder']==seal.DECODER==digest(e/'smoke/decoder.so'),
         'interpreter or decoder')
    return stamp


def check_locks(e):
    for sub,f,field in [('', 'base','approved'),('','baseline','files'),('','candidate','approved'),
                        ('bands','freeze','files'),('height','reference','files'),('grid','freeze','files'),('cli','freeze','files'),
                        ('smoke','freeze','files')]:
        root = e/sub
        for key,v in read(root/(f+'.json'))[field].items():
            path = root/key
            need([path.stat().st_size,digest(path)]==v,'changed '+key)
    need(digest(e/'review/series_jobs.py')==digest(e/'smoke/tools/acceptance/jobs.py')
         and digest(e/'review/smoke.py')==digest(e/'smoke/tools/acceptance/smoke.py')
         and digest(e/'review/height.py')==read(e/'height/freeze.json')['collector'],'collector provenance')
    for name in ('candidate.py','measure.py'):
        need(digest(e/'review'/name)==digest(e/'tools'/name),'duplicate collector')


def origins(e):
    aux = e/'inputs'
    cand = read(e/'candidate.json')
    prior = read(e/'receipt.json')
    need(digest(e/'report.json')==prior['first']==prior['replay']==seal.M2 and prior['differences']==[]
         and digest(aux/'m2.json')==prior['manifest'],'M2 identity')
    need(digest(aux/'fault.json')=='70f0f91d783b0c815c713ad8f59a5f5f2c66dd948c2ebc871618e18b3bb3e6f3',
         'M2 fault manifest')
    original = read(e/'report.json')['origins']
    parent = read(aux/'m2.json')
    fault = read(aux/'fault.json')
    need(digest(aux/'direct.c')==fault['tools/fault/direct.c'][1] and
         digest(aux/'c_client.c')==read(e/'grid/parent.json')['tools/c_client.c'][1],'client source')
    for key in ('decoder.so','trio.rgba','tools/acceptance/webp.c','tools/acceptance/sequence.py',
                'tools/d1/observe.py','tools/fault/inject.py','tools/matrix/identity.py'):
        need(digest(e/'smoke'/key)==parent[key][1],'M2 supporting tool')
    checked = {}
    for arch in ledger.ARCHES:
        d = e/arch
        old = original[arch]
        root = d/'P1/candidate'
        record = cand['builds'][arch]
        sdk = package.verify(root)
        b = read(root/'build.json')
        need(record==dict(id=b['build_id'],sdk=digest(root/'sdk.tar.gz'),build=digest(root/'build.json'))
             and cand['commit']==b['commit'] and not b['baseline'] and b['target']==arch+'-unknown-linux-gnu'
             and b['command'][:4]==['cargo','rustc','--release','--frozen'],'candidate')
        source = origin.source(e,b)
        origin.target((root/'raw/cargo.log').read_text(),b['target'])
        files_in_sdk = origin.inside(root/'sdk.tar.gz',b['build_id'])
        origin.external(files_in_sdk,b)
        for f in ('candidate.py','measure.py','probe.c'):
            need(source['tools/memory/'+f]==(e/'tools'/f).read_bytes(),'memory tool source')
        frozen = e/'smoke'
        m = frozen/arch
        parent_d1 = read(frozen/'parents'/arch/'d1.json')
        binding = read(m/'build.json')
        a = digest(d/'A/libsharpyuv.so.0')
        p0 = digest(d/'P0/libsharpyuv.so.0')
        p1 = digest(d/'P1/libsharpyuv.so.0')
        need(a==sdk['upstream'][sequence.SHARP]==old['A'] and p0==old['B'] and
             p1==b['raw']['libsharpyuv_c.so'] and len({a,p0,p1})==3,'mixed generations')
        need(digest(d/'libwebp.so.7')==digest(m/sequence.WEB)==old['shared']
             and digest(m/'libwebp.a')==old['libwebp']==binding['webp_archive'],'libwebp identity')
        need(files(aux/arch/'include')==read(d/'clients.json')['headers'] and
             digest(m/'direct.o')==fault[arch+'/direct.o'][1] and
             digest(m/'client.o')==parent_d1['upstream']['client.o'][1] and
             digest(aux/arch/'client.c')==parent_d1['frozen']['client.c'][1],'client inputs')
        for k in ('webp','webp.o','direct','client','enter','A/webp','A/direct'):
            need(digest(m/k)==parent[arch+'/'+k][1],'M2 consumer '+k)
        for suffix in ('-compile.json','-shared.json'):
            for name,lock in [('webp',parent),('direct',fault)]:
                k = arch+'/'+name+suffix
                need(digest(aux/k)==lock[k][1],'compile records')
        for p,sharp,archive in [('A',a,old['archives']['static']),('B',p1,b['raw']['libsharpyuv_c.a'])]:
            need(digest(m/p/sequence.SHARP)==binding[p]['sharp']['sha256']==sharp and
                 digest(m/p/'libsharpyuv.a')==binding[p]['archive']==archive,'tested provider')
            sequence.identity.static_sources(m,binding,p,'direct')
            link = read(m/p/'client-link.json')
            need(link==read(m/'A/client-link.json') and
                 link['argv'][1:]==['client.o','libsharpyuv.a','-lm','-pthread',
                                    '-Wl,-Map=client.map,--cref,-t,-t','-o','sclient']
                 and read(m/p/'client-inputs.json')=={'client.o':digest(m/'client.o'),'libsharpyuv.a':archive}
                 and digest(m/p/'client')==binding[p]['client']['sha256'],'calibration inputs')
            s_link.sources('client',s_link.selected((m/p/'link.map').read_text(),(m/p/'client-link.stdout').read_text()))
        neg = {}
        for name in (sequence.SHARP,'libsharpyuv.a'):
            mixed = dict(files_in_sdk)
            mixed['lib/'+name] = (m/'A'/name).read_bytes()
            neg[name] = ledger.failed_control(origin.external,'external build mismatch '+name,mixed,b)
        checked[arch] = dict(record,commit=cand['commit'],A=a,P0=p0,P1=p1,shared=old['shared'],
                             static=old['libwebp'],archive=b['raw']['libsharpyuv_c.a'],controls=neg)
    return checked,source


def blobs(e):
    used = set()
    for pattern in ('*/*/runs/*.json','height/*/*.json','grid/*/results/*/*/*/*.json'):
        for f in e.glob(pattern):
            j = read(f)
            if 'input' in j:
                used.add(j['input'][0])
                used.update(pair[0] for pair in j['output'])
            else:
                used.add(j['output'][0])
    need(used=={f.name for f in (e/'blobs').iterdir()},'unreferenced or missing blob')
    lengths = {}
    for key in sorted(used):
        h = hashlib.sha256()
        decoder = zlib.decompressobj()
        n = 0
        with (e/'blobs'/key).open('rb') as stream:
            for chunk in iter(lambda: stream.read(32768),b''):
                raw = decoder.decompress(chunk)
                n += len(raw)
                h.update(raw)
        need(decoder.eof and not decoder.unused_data and h.hexdigest()==key,'payload identity')
        lengths[key]=n
    return lengths


def series(v,label):
    arch,grade = label.split('-')
    vm = v/'raw'/label
    result = sequence.assess(v,arch,grade,vm)
    for stage in ('A','B','swap' if grade=='S1' else 'rollback'):
        for phase in ('F1','F2'):
            key, = [k for k in result['observed'] if k.endswith('-'+stage+'-'+phase+'-series')]
            rows = result['observed'][key]['records']
            need(len(rows)==106 and [row['id'] for row in rows if row['expected']]==[1,3,4,5,105,106],
                 'series completeness')
            if phase=='F1':
                need(all(row['actual']==row['expected'] for row in rows),'conversion count')
            else:
                need(all(row['actual'] is None for row in rows),'F2 cannot infer calls')
    return result


def table(name,rows):
    with Path(name).open('x',newline='') as stream:
        writer = csv.writer(stream,lineterminator='\n')
        writer.writerows(rows)


def export(report):
    rows = [['run','arch','provider','mode','w','h','pad','alpha','pattern','fault_case','adapter_B','core_B',
             'temp_peak_B','cold_table_heap_B','named_tables_B','caller_B','process_hwm_KiB','output_B','sha256']]
    memory = report['memory']
    for key,r in sorted(memory['runs'].items()):
        row = r['requests'][1]
        names = memory['tables'][r['arch']+'/'+r['provider_name']]
        rows.append([key,r['arch'],r['provider_name'],r['mode'],*r['case'],row['adapter'],row['core'],row['temporary'],
                     r['requests'][0]['table_heap_added'],sum(names.values()),row['caller'],row['vmhwm_kib'],row['output_bytes'],
                     r['output'][0][0]])
    table('memory.csv',rows)
    rows = [['group','job','requests','expected','observed','first_webp','last_webp']]
    for label,group in sorted(report['series'].items()):
        for job,row in sorted(group['observed'].items()):
            if job.endswith('-series'):
                data = row['records']
                rows.append([label,job,len(data),sum(i['expected'] for i in data),
                             sum(i['actual'] for i in data) if '-F1-' in job else None,data[0]['webp'],data[-1]['webp']])
    table('series.csv',rows)
    rows = [['run','entry','started','returned','successful','outputs','stream_bytes','sha256']]
    for key,r in sorted(report['grid'].items()):
        for fn,c in sorted(r['counts'].items()):
            rows.append([key,fn,c['started'],c['returned'],c['successful'],c['outputs'],*reversed(r['output'])])
    table('grid.csv',rows)
    with Path('report.json').open('x') as f:
        json.dump(report,f,sort_keys=True,separators=(',',':'),ensure_ascii=False)
        f.write('\n')


def run(e):
    stamp = inventory(e)
    check_locks(e)
    need(read(e/'index.json')==seal.series_index(e),'request index')
    info,source = origins(e)
    sizes = blobs(e)
    need({d.name for d in (e/'smoke/raw').iterdir()}==set(seal.GROUPS),'unexpected guest')
    guest = {label:series(e/'smoke',label) for label in seal.GROUPS}
    excluded = read(e/'inputs/excluded-qemu.json')
    usage = zlib.decompress((e/'inputs/excluded-qemu.zlib').read_bytes())
    need(excluded['status']==1 and excluded['output']==[hashlib.sha256(usage).hexdigest(),len(usage)]
         and b'failed output changed' in (e/'inputs/excluded-pilot.log').read_bytes(),'excluded runs')
    report = dict(seal=stamp,origins=info,blobs=sizes,bands=regress.bands(e),regression=regress.regression(e,source),
                  grid=regress.grid(e,sizes),memory=ledger.audit(e,sizes),cli=regress.cli(e),series=guest,
                  parent_M2=seal.M2,P0_full=None,F3=None,release=None,formal_scans=None,
                  excluded=['inputs/excluded-qemu.json','inputs/excluded-pilot.log'],scope='P1 ARGB8 diagnostics and selected regression only')
    coverage = dict(memory=len(report['memory']['runs']),grid=len(report['grid']),cli=len(report['cli']),
                    series=sum(len(r['outputs']) for r in read(e/'index.json').values()),
                    diagnostics=len(report['regression']),bands=len(report['bands']['diagnostic']))
    need(coverage==read(e/'rules.json')['coverage'],'coverage totals')
    report['coverage'] = coverage
    export(report)


if __name__=='__main__':
    root = Path(sys.argv[1]).resolve()
    restrict(root)
    sys.path[:0] = [str(root/k) for k in ('review','tools','smoke/tools/acceptance','grid/tools')]
    import seal
    import sequence
    import origin
    import s_link
    import package
    import ledger
    import regress
    from measure import digest, files, need, read
    run(root)

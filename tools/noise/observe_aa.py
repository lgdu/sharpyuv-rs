# SPDX-License-Identifier: BSD-3-Clause
# Appended to the frozen scan observer prelude. One GDB session per boot.
import os
import shutil
import subprocess
from itertools import groupby

now=obs.clock
plan=json.loads(Path('/jobs.json').read_bytes())
b=json.loads(Path('/build.json').read_bytes())
root=Path(plan['root'])
results=Path('/results')
cache={}


def dump(f,data):
    with f.open('x') as stream:
        json.dump(data,stream,separators=(',',':'))


def snapshot():
    files={}
    for f in root.rglob('*'):
        k='/'+str(f.relative_to(root))
        if f.is_symlink():
            files[k]=dict(link=os.readlink(f))
        elif f.is_file():
            st=f.stat()
            ident=(st.st_dev,st.st_ino,st.st_ctime_ns,st.st_size)
            if ident not in cache:
                cache[ident]=hashlib.sha256(f.read_bytes()).hexdigest()
            files[k]=dict(inode=st.st_ino,dev=[os.major(st.st_dev),os.minor(st.st_dev)],sha256=cache[ident])
    return files


def permit(raw,probes):
    return not probes and ' breakpoint ' not in raw


def guard(label):
    probes=state(label)
    if label=='before' or label.startswith('deny-') or label=='after':
        row=obs.trace['states'][-1]
        row['allowed']=permit(row['raw'],probes)
        if row['allowed']==label.startswith('deny-'):
            raise RuntimeError('stage gate '+label)
    return probes


obs.state=guard


def audit(label):
    raw=obs.command('info breakpoints')
    probes=[bp.number for bp in gdb.breakpoints() if bp.is_valid()]
    if not permit(raw,probes) or any(i.pid for i in gdb.inferiors()):
        raise RuntimeError('GDB session still active')
    return dict(label=label,raw=raw,probes=probes,ns=now(),inferiors=obs.command('info inferiors'))


def measure(item,out):
    changes=[]
    listeners=[]
    def listen(verb):
        def record_change(bp):
            changes.append([now(),verb,bp.number])
        return record_change
    for action in ('created','deleted','modified'):
        channel=getattr(gdb.events,'breakpoint_'+action)
        callback=listen(action)
        channel.connect(callback)
        listeners.append((channel,callback))
    cmd=['/clock',str(root),b['cwd'],str(out/'stdout'),str(out/'maps.bin'),*item['argv']]
    log=dict(id=item['id'],session=os.getpid(),clock='CLOCK_MONOTONIC',backend=gdb.VERSION,
             python=sys.version,cmd=cmd,changes=changes,before=audit('before'),launch=now())
    with (out/'clock.log').open('xb') as f, (out/'stderr').open('xb') as err:
        rc=subprocess.call(cmd,stdout=f,stderr=err,env={'LC_ALL':'C'})
    log.update(finish=now(),after=audit('after'),exit=rc)
    dump(out/'timer.json',log)
    for channel,callback in listeners:
        channel.disconnect(callback)
    if rc or changes:
        raise RuntimeError(('timer',item['id'],rc,changes))


last='A'
reference={}
for (stage,phase),items in groupby(plan['jobs'],lambda j:(j['stage'],j['phase'])):
    group=list(items)
    name=stage+'-'+phase
    p=group[0]['case']['provider']
    dyn=group[0]['case']['grade']!='S1'
    obs.command('file')
    accepted=audit('admit-'+name)
    if stage=='A' and phase=='F1' and not dyn:
        Path('/normal').rename(root/b['cwd'][1:]/'upstream/client')
    if p!=last:
        for k in (['sharp'] if dyn else ['direct','webp']):
            tmp=Path('/incoming')
            shutil.copy('/providers/'+p+'/'+k,tmp)
            tmp.replace(Path(str(root)+b[p][k]['path']))
        last=p
    tree=snapshot()
    section=dict(before=tree,admit=accepted,session=os.getpid(),start=now(),provider=p,
                 ids=[item['id'] for item in group])
    exe=None
    for item in group:
        with open('/dev/console','w') as console:
            print(item['id'],now(),file=console)
        out=results/item['id']
        out.mkdir()
        c=item['case']
        who=c['consumer']
        if tree[item['argv'][0]]['sha256']!=item['exe'] or c['provider']!=p:
            raise RuntimeError('identity')
        if phase=='AA':
            measure(item,out)
        else:
            new=str(root)+item['argv'][0]
            if exe!=new:
                obs.command('file '+new)
                exe=new
            if who=='client' and not dyn:
                symbols=json.loads(Path('/F0-symbols.json').read_bytes())
            else:
                symbols=list(b[p]['sharp' if dyn else who]['symbols'])
            if dyn and who not in ('direct','client'):
                symbols+=b['shared']['libwebp.so.7.2.0']['symbols']
            item.update(root=str(root),symbols=symbols,omit=item.get('omit',''),first_kernel=True,
                        kernels=[s['fn'] for s in symbols if not s['fn'].startswith(('SharpYuv','WebP'))
                                 or s['fn'].startswith('SharpYuvUpdate')])
            obs.initialize(out,item)
            obs.record=original
            if 'sites' in item:
                obs.trace.update(scans=[],method='all-stop/synchronous')
                item['symbols'].extend(item['sites'])
                obs.record=record
            obs.observe()
            if obs.trace['exit'] or obs.trace['argv']!=item['argv']:
                raise RuntimeError('process '+item['id'])
        Path(str(root)+item['argv'][-1]).rename(out/'output')
        if stage!='F0' and item['mode']!='gate':
            mode=item['mode']
            digest=hashlib.sha256((out/'output').read_bytes()).hexdigest()
            if stage=='A' and phase=='F1':
                reference[mode]=digest
            if reference[mode]!=digest:
                raise RuntimeError('output drift '+item['id'])
            if phase=='F1':
                fn='SharpYuvConvert'
                calls=[x for x in obs.trace['events'] if x['fn']==fn and x['kind']=='return']
                required={'serial':20,'duo':4,'bgra':8,'pad':8,'rgb':8}.get(mode,1)
                if len(calls)!=required or any(x['result']!=1 for x in calls):
                    raise RuntimeError('incomplete calls '+item['id'])
    section.update(stop=now(),after=snapshot(),released=audit('release-'+name))
    if tree!=section['after']:
        raise RuntimeError('tree drift')
    dump(results/(name+'.json'),section)
(results/'done').touch(exist_ok=False)

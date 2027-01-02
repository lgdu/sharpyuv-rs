# SPDX-License-Identifier: BSD-3-Clause
# Executed by GDB after the frozen scan, audit and CPU clock prelude.
import fcntl
import zlib
import traceback

e=pre.parent
a=os.uname().machine
g=os.environ['NATIVE_GRADE']
block=os.environ['NATIVE_BLOCK']
run=Path(os.environ['NATIVE_WORK'])
root=run/'root'
results=e/'raw'/block/g
b=json.loads((pre/'build.json').read_bytes())
dyn=g!='S1'
jobs=json.loads((pre/'jobs'/g/(block+'.json')).read_bytes())
functional=block=='functional'
ref={} if functional else json.loads((e/'raw/functional'/g/'reference.json').read_bytes())
cache={}
legacy=open(e.parent/'legacy.lock','a')


def require(ok,reason):
    if not ok:
        raise ValueError(reason)


def packed(path,obj):
    with path.open('xb') as f:
        f.write(zlib.compress(json.dumps(obj,separators=(',',':')).encode(),1))


def switch(side):
    for key in (['sharp'] if dyn else ['webp','direct','photo']):
        source=pre/'photo' if key=='photo' else pre/a
        file={'sharp':'libsharpyuv.so.0.1.2','photo':'webp'}.get(key,key)
        tmp=run/'fresh'
        shutil.copy(source/side/file,tmp)
        tmp.replace(root/b[side][key]['path'][1:])


def observed(item,folder):
    who=item['case']['consumer']
    p=item['case']['provider']
    if who=='client' and not dyn:
        syms=json.loads((pre/a/'F0-symbols.json').read_bytes())
    else:
        syms=list(b[p]['sharp' if dyn else who]['symbols'])
    if dyn and who not in ('direct','client'):
        syms+=b['shared']['libwebp.so.7.2.0']['symbols']
    req=dict(item,root=str(root),symbols=syms,omit=item.get('omit',''),first_kernel=True,
             kernels=[s['fn'] for s in syms if not s['fn'].startswith(('SharpYuv','WebP'))
                      or s['fn'].startswith('SharpYuvUpdate')])
    obs.initialize(folder,req)
    obs.record=original
    if item['phase']=='F1' and item['stage'] in ('A','B') and item['mode']!='duo':
        obs.record=profile
    if 'sites' in item:
        obs.trace.update(scans=[],method='all-stop/synchronous')
        syms.extend(item['sites'])
        obs.record=record
    obs.observe()
    t=obs.trace
    require(not t['exit'] and t['argv']==item['argv'],'process identity')
    if item['stage']!='F0' and item['phase']=='F1':
        seq=[x['result'] for x in t['events'] if x['kind']=='return' and x['fn']=='SharpYuvConvert']
        n={'webp':dict(serial=20,duo=4,gate=1).get(item['mode']),'direct':8,'photo':2,'cwebp':1}[who]
        require(seq==[1]*n,'observed calls '+item['id'])
    return dict(trace=t)


def timed(item,folder):
    source=ref[item['mode']]
    p=item['case']['provider']
    names=sorted(source['images'][p])
    listeners=[]
    changes=[]
    def listen(action):
        def watch(bp):
            changes.append([now(),action,bp.number])
        return watch
    for action in ('created','modified','deleted'):
        bus=getattr(gdb.events,'breakpoint_'+action)
        fn=listen(action)
        bus.connect(fn)
        listeners.append((bus,fn))
    attempts=[]
    for attempt in range(4):
        cmd=[str(pre/'photo/clock'),str(root),b['cwd'],str(folder/'stdout'),str(folder/'maps'),
             str(item['cpu']),str(1 if item['cpu']!=1 else 0),','.join(names),*item['argv']]
        timer=dict(cmd=cmd,id=item['id'],session=os.getpid(),backend=gdb.VERSION,clock='CLOCK_MONOTONIC',
                   before=audit('before'),launch=now(),changes=changes)
        p0=subprocess.run(cmd,capture_output=True,env={'LC_ALL':'C'})
        timer.update(finish=now(),after=audit('after'),exit=p0.returncode,raw=p0.stdout.decode(),
                     errors=p0.stderr.decode())
        require(not changes and p0.returncode in (0,3),str(timer)[:1500])
        if not p0.returncode:
            timer['maps']=(folder/'maps').read_text()
            break
        output=root/item['argv'][-1][1:]
        timer.update(stdout=(folder/'stdout').read_text(),output=retain(output.read_bytes()))
        attempts.append(timer)
        output.unlink()
        (folder/'stdout').unlink()
    require(not p0.returncode,'mapping evidence unavailable '+item['id'])
    for channel,callback in listeners:
        channel.disconnect(callback)
    return dict(timer=timer,rejected=attempts)


def retain(data):
    tag=hashlib.sha256(data).hexdigest()
    store=e/'raw/blobs'/tag
    if store.exists():
        require(store.read_bytes()==data,'payload drift')
    else:
        tmp=run/'blob'
        tmp.write_bytes(data)
        try:
            os.link(tmp,store)
        except FileExistsError:
            require(store.read_bytes()==data,'shared blob')
        tmp.unlink()
    return tag


def collect():
    prev='A'
    locked=False
    exe=None
    for (stage,phase),items in groupby(jobs,lambda x:(x['stage'],x['phase'])):
        items=list(items)
        section_id=stage+'-'+phase
        if not functional:
            if items[0]['family']=='legacy' and not locked:
                fcntl.flock(legacy,fcntl.LOCK_EX)
                locked=True
            if items[0]['family']=='corpus' and locked:
                fcntl.flock(legacy,fcntl.LOCK_UN)
                locked=False
        obs.command('file')
        exe=None
        before=audit('admit-'+section_id)
        p=items[0]['case']['provider']
        if not dyn and stage=='A' and phase=='F1':
            (run/'normal').replace(root/b['cwd'][1:]/'upstream/client')
        if p!=prev:
            switch(p)
        prev=p
        tree=snapshot()
        stage_info=dict(start=now(),before=tree,admit=before,session=os.getpid(),
                        ids=[j['id'] for j in items],provider=p,root=str(root))
        print(g,block,section_id,len(items),flush=True)
        for j in items:
            uid=j['id']
            folder=run/uid
            folder.mkdir()
            require(tree[j['argv'][0]]['sha256']==j['exe'] and j['case']['provider']==p,uid+' executable')
            os.sched_setaffinity(0,{j['cpu']})
            if functional:
                current=str(root)+j['argv'][0]
                if exe!=current:
                    obs.command('file '+current)
                    exe=current
                meta=observed(j,folder)
            else:
                meta=timed(j,folder)
            output=root/j['argv'][-1][1:]
            data=output.read_bytes()
            checksum=retain(data)
            meta.update(id=uid,stdout=(folder/'stdout').read_text(),bytes=len(data),output=checksum,
                        stderr=(folder/'stderr').read_text() if functional else '')
            if stage!='F0':
                mode=j['mode']
                if functional:
                    info=ref.setdefault(mode,dict(output=checksum,images={}))
                    image={key:v['sha256'] for key,v in meta['trace']['maps']['files'].items()}
                    require(info['images'].setdefault(p,image)==image,uid+' loaded files')
                require(ref[mode]['output']==checksum,uid+' output mismatch')
            packed(results/(uid+'.z'),meta)
            output.unlink()
            shutil.rmtree(folder)
        stage_info.update(stop=now(),after=snapshot(),released=audit('release-'+section_id))
        require(stage_info['before']==stage_info['after'],'runtime drift')
        packed(results/(section_id+'.stage'),stage_info)
    if functional:
        dump(results/'reference.json',ref)
    dump(results/'exit.json',dict(session=os.getpid(),ns=now(),state=audit('exit')))


try:
    collect()
except Exception:
    traceback.print_exc()
    raise

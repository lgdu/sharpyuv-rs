# SPDX-License-Identifier: BSD-3-Clause
"""Guest-only Linux tracefs capture of the test processes in a disposable, offline VM."""
import errno
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

sys.path.insert(0, '/suite')
from probes import definitions
from reader import calibrate
from spec import CLIENTS, ROOTS, ENV, digest, need, read, write

clock = time.monotonic_ns
out = Path('/results')
tr = Path('/sys/kernel/tracing')
b = read('/build.json')
plan = read('/plan.json')
cwd = b['cwd']
grade = plan['grade']
root = Path(ROOTS[grade])
static = grade == 'S1'
arch = os.uname().machine
env = dict(v.split('=',1) for v in ENV)
env['PWD'] = cwd
if arch == 'aarch64':
    env['SHLVL'] = '1'
cache = {}


def path(name):
    return root/name.lstrip('/')


def identity(f):
    st = f.stat()
    k = st.st_dev, st.st_ino, st.st_size, st.st_ctime_ns
    if k not in cache:
        cache[k] = digest(f)
    return dict(dev=[os.major(st.st_dev),os.minor(st.st_dev)],inode=st.st_ino,sha256=cache[k])


def snapshot():
    files = {}
    for f in root.rglob('*'):
        if f.is_symlink():
            files['/'+str(f.relative_to(root))] = dict(link=os.readlink(f))
        elif f.is_file():
            files['/'+str(f.relative_to(root))] = identity(f)
    return files


def state():
    return dict(ns=clock(), definitions=(tr/'uprobe_events').read_text(), enabled=(tr/'set_event').read_text(),
                tracing=(tr/'tracing_on').read_text().strip(), pids=(tr/'set_event_pid').read_text().strip(),
                tracer=(tr/'current_tracer').read_text().strip(), profile=(tr/'uprobe_profile').read_text(),
                clock=(tr/'trace_clock').read_text().strip())


def clear(s):
    return s['tracing']=='0' and not (s['definitions'].strip() or s['enabled'].strip() or s['profile'].strip())


def control(line):
    # The VM is booted solely for this run. Never access the host's tracefs.
    fd = os.open(tr/'uprobe_events', os.O_WRONLY|os.O_APPEND)
    try:
        value = (line+'\n').encode()
        need(os.write(fd,value)==len(value),'tracefs registration')
    finally:
        os.close(fd)


def config():
    cfg = {}
    for f in sorted((tr/'events/grid').glob('grid_*')):
        cfg[f.name] = dict(id=int((f/'id').read_text()),enabled=(f/'enable').read_text().strip(),
                           filter=(f/'filter').read_text().strip(),format=(f/'format').read_text())
    return cfg


def maps(pid):
    proc = Path('/proc')/str(pid)
    raw = (proc/'maps').read_text()
    files = {}
    for line in raw.splitlines():
        values = line.split(None,5)
        if len(values)!=6 or not values[-1].startswith('/'):
            continue
        name = values[5]
        need(name.startswith(str(root)+'/'),'mapping outside target')
        f = Path(name)
        files[name.removeprefix(str(root))] = identity(f)
    return dict(ns=clock(), pid=pid, ticks=int((proc/'stat').read_text().split()[21]),
                root=os.readlink(proc/'root'), exe=os.readlink(proc/'exe'), cwd=os.readlink(proc/'cwd'),
                argv=(proc/'cmdline').read_bytes().decode().split('\0')[:-1],
                env=sorted((proc/'environ').read_bytes().decode().split('\0')[:-1]),
                maps=raw, files=files, mountinfo=(proc/'mountinfo').read_text())


def enter():
    os.chroot(root)
    os.chdir(cwd)


def run(job):
    uid = job['id']
    folder = out/uid
    folder.mkdir()
    work = path(cwd+'/runs/'+uid)
    work.mkdir()
    gate = work/'start'
    os.mkfifo(gate)
    who, p = job['who'], job['provider']
    obj = b[p][who if static else 'sharp']
    target = path(obj['path'])
    plain = job['phase']=='F2'
    need(digest(path(job['argv'][0]))==job['exe'] and digest(target)==obj['sha256'],'consumer or provider')
    (tr/'trace').write_text('\n')
    before = state()
    need(clear(before),'residual observer')
    record = dict(id=uid,before=before,binding=identity(target),changes=[])
    defs = {} if plain else definitions(arch,str(root),obj['symbols'])
    for key, line in defs.items():
        control(line)
        record['changes'].append([clock(),'register',key,int((tr/'events/grid'/key/'id').read_text())])
    if defs:
        (tr/'events/grid/enable').write_text('1')
        (tr/'tracing_on').write_text('1')
    record['config'] = config()
    record['ready'] = state()
    need(not plain or clear(record['ready']),'F2 blocked')
    record['start'] = clock()
    with (folder/'stdout').open('xb') as stdout, (folder/'stderr').open('xb') as stderr:
        proc = subprocess.Popen(job['argv'], stdout=stdout, stderr=stderr, preexec_fn=enter, env=env)
        while True:
            try:
                fd = os.open(gate, os.O_WRONLY | os.O_NONBLOCK)
                break
            except OSError as ex:
                if ex.errno!=errno.ENXIO or proc.poll() is not None or clock()-record['start']>30*10**9:
                    raise
                time.sleep(.002)
        record['process'] = maps(proc.pid)
        record['release'] = clock()
        payload = Path('/suite/4x2.rgba').read_bytes() if who=='client' else b'\1'
        need(os.write(fd,payload)==len(payload),'start gate')
        os.close(fd)
        record['exit'] = proc.wait(timeout=600)
    record['stop'] = clock()
    record['stopped'] = state()
    if defs:
        (tr/'tracing_on').write_text('0')
    record['stats'] = {f.parent.name:f.read_text() for f in (tr/'per_cpu').glob('cpu*/stats')}
    trace = (tr/'trace').read_bytes()
    (folder/'trace').write_bytes(trace)
    if job['residue']:
        record['denied'] = {k:state() for k in ('F2','F3')}
        need(all(not clear(s) for s in record['denied'].values()),'residue accepted')
    if defs:
        (tr/'events/grid/enable').write_text('0')
        record['disabled'] = config()
        for key in defs:
            control('-:grid/'+key)
            record['changes'].append([clock(),'unregister',key,record['config'][key]['id']])
    record['after'] = state()
    need(clear(record['after']),'unreleased probes')
    gate.unlink()
    for f in work.iterdir():
        f.rename(folder/f.name)
    work.rmdir()
    record['files'] = {f.name:[f.stat().st_size,digest(f)] for f in folder.iterdir()}
    write(folder/'process.json',record)
    need(record['exit']==int(job['mode']=='reject'),f"exit {uid} {record['exit']}")
    return folder


def main():
    need(os.getpid()!=1 and arch==b['arch'] and Path('/proc/1/comm').read_text().strip() in
         ('init','sh') and 'GridVM=1' in Path('/proc/cmdline').read_text(),'isolated guest required')
    out.mkdir()
    (tr/'tracing_on').write_text('0')
    (tr/'trace_clock').write_text('mono')
    (tr/'buffer_size_kb').write_text('32768')
    (tr/'options/record-tgid').write_text('1')
    (tr/'options/overwrite').write_text('0')
    need(clear(state()),'dirty guest')
    write(out/'machine.json',dict(uname=list(os.uname()),cmdline=Path('/proc/cmdline').read_text(),
          cpu=Path('/proc/cpuinfo').read_text(),build=digest('/build.json'),plan=digest('/plan.json'),
          python=sys.version,interpreter=digest(sys.executable),options=(tr/'trace_options').read_text(),
          suite={f.name:digest(f) for f in Path('/suite').iterdir()}))
    previous = 'A'
    stable = {}
    for job in plan['jobs']:
        print(job['id'],clock()//1000000,flush=True)
        provider = job['provider']
        if previous!=provider:
            need(clear(state()),'provider switch with live probes')
            for who in ((*CLIENTS,'client') if static else ('sharp',)):
                dest = path(b[provider][who]['path'])
                tmp = Path('/incoming')
                shutil.copy('/providers/'+provider+'/'+who,tmp)
                tmp.replace(dest)
            previous=provider
        before = snapshot()
        folder = run(job)
        if job['phase']=='F0':
            target = b[provider][job['who'] if static else 'sharp']
            write(folder/'gate.json',calibrate(folder,job,target,arch,grade))
        if job['mode']=='grid' and job['stage'] in ('baseline','A'):
            hashes = [digest(folder/file) for file in ('inputs','stdout')]
            need(stable.setdefault('A',hashes)==hashes,'A/A instability')
        after = snapshot()
        need(before==after,'installation changed in flight')
        write(folder/'tree.json',dict(before=before,after=after))
    print('complete',clock()//1000000,flush=True)


if __name__=='__main__':
    main()

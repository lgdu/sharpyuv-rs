# SPDX-License-Identifier: BSD-3-Clause
"""Synchronous stops in GDB. The observer never executes code in the inferior."""
import hashlib
import json
from pathlib import Path
import sys
import time
import gdb

sys.path.insert(0, '/tools/d1')
import observe as obs

original = obs.record
original_state = obs.state
lane = gdb.convenience_variable('lane')


def state(label):
    probes = original_state(label)
    if label == 'stopped' and 'scans' in obs.trace:
        counts = {name: int(obs.active[pc].hit_count) for pc,name in obs.targets.items()
                  if name.startswith('scan.')}
        obs.trace['scanner_hits'] = counts
        obs.trace['loss'] = sum(counts.values()) - len(obs.trace['scans'])
    return probes


obs.state = state


def memory(address, n):
    return bytes(obs.inferior.read_memory(address, n))


def barrier():
    # Two independent GDBs, one inferior apiece. Establish overlap, not a duration.
    Path('/ready' + str(int(lane))).touch(exist_ok=False)
    deadline = obs.clock() + 120_000_000_000
    while not Path('/ready' + str(1-int(lane))).exists():
        if obs.clock() > deadline:
            raise RuntimeError('missing second inferior')
        time.sleep(.01)
    obs.trace['barrier'] = obs.clock()


def record():
    pc = obs.reg(obs.pc_reg)
    name = obs.targets.get(pc, '')
    if not name.startswith('scan.'):
        original()
        if name == 'SharpYuvConvertWithOptions':
            args = obs.trace['events'][-1]['args']
            data = memory(min(args[:3]), args[4]*args[14])
            obs.trace['source_bytes'] = hashlib.sha256(data).hexdigest()
        return
    sp = obs.reg(obs.sp_reg)
    tid = gdb.selected_thread().ptid[1]
    ret = obs.reg('x30') if obs.arm else obs.read(sp, '<Q')[0]
    regs = [obs.reg(r) for r in obs.arg_regs[:4]]
    t = obs.trace
    row = dict(id=t['id'], pid=obs.inferior.pid, ticks=t['ticks'], tid=tid, ns=obs.clock(),
               pc=pc, sp=sp, ret=ret, regs=regs, probe=obs.hits[:],
               stack=obs.frames[tid][:], fn=name, entry=memory(pc, 8).hex(),
               origin=memory(ret-(4 if obs.arm else 6), 4 if obs.arm else 6).hex())
    if name == 'scan.import':
        row['window'] = obs.read(regs[1], '<6QB')
    elif name == 'scan.emit':
        row['slices'] = obs.read(regs[0], '<8Q')
    elif name == 'scan.end':
        row['sums'] = obs.read(regs[0], '<4Q')
    t['scans'].append(row)
    if name == 'scan.import' and lane is not None and 'barrier' not in t:
        barrier()


obs.command("set print thread-events off")
obs.command("set auto-solib-add off")
obs.command("set confirm off")
obs.command("set pagination off")
jobs = json.loads(Path('/batch.json').read_bytes())
if lane is not None:
    jobs = [jobs[int(lane)]]
exe = None
for item in jobs:
    new = item['root'] + item['argv'][0]
    if exe != new:
        obs.command("file " + new)
        exe = new
    out = Path('/results')/item['id']
    out.mkdir()
    obs.initialize(out, item)
    obs.record = original
    if 'sites' in item:
        obs.trace.update(scans=[], method='all-stop/synchronous')
        if item['phase'] == 'F1':
            item['symbols'].extend(item['sites'])
            obs.record = record
    obs.observe()
    if obs.trace['exit'] or obs.trace['argv'] != item['argv']:
        raise RuntimeError((item['id'], obs.trace['exit']))
    Path(item['root'] + item['argv'][-1]).rename(out/'output')
    with open('/dev/console','w') as console:
        print(item['id'],item['case']['sample'],len(obs.trace.get('scans', [])),file=console)
Path('/done' + ('' if lane is None else str(int(lane)))).touch(exist_ok=False)

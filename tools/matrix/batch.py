# SPDX-License-Identifier: BSD-3-Clause
"""One GDB per stage and phase. No inferior survives a request."""
import json
import os
from pathlib import Path
import sys
import gdb

sys.path.insert(0,'/tools/d1')
import observe as obs

obs.command("set pagination off")
obs.command("set confirm off")
obs.command("set print thread-events off")
obs.command("set auto-solib-add off")
exe = None
for item in json.loads(Path('/batch.json').read_text()):
    new = item['root'] + item['argv'][0]
    if exe != new:
        obs.command("file " + new)
        exe = new
    out = Path('/results')/item['id']
    out.mkdir()
    obs.initialize(out, item)
    obs.observe()
    if obs.trace['exit'] or obs.trace['argv'] != item['argv']:
        raise RuntimeError((item['id'],obs.trace['exit'],obs.trace['argv'],item['argv']))
    target = Path(item['root'] + item['argv'][-1])
    target.rename(out/'output')
    if item['index'] % 20 == 0:
        with open('/dev/console','w') as console:
            print(item['id'],item['case']['sample'],obs.clock()//1000000,file=console)
Path('/done').touch(exist_ok=False)

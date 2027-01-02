# SPDX-License-Identifier: BSD-3-Clause
"""Track the exact QEMU child created by this worker, without /proc/.../children."""
from pathlib import Path
import os
import subprocess
import time


def monitor(args):
    proc=subprocess.Popen(args)
    samples=[]
    parent=Path('/proc')/str(proc.pid)
    while proc.poll() is None:
        try:
            threads={}
            names={}
            views={}
            for task in (parent/'task').iterdir():
                status=(task/'status').read_text().splitlines()
                views[task.name]=[x for x in status if x.startswith(('Name:','Tgid:','Pid:','Cpus_allowed_list:'))]
                names[task.name]=(task/'comm').read_text().strip()
                threads[task.name]=sorted(os.sched_getaffinity(int(task.name)))
            if threads:
                samples.append(dict(ns=time.time_ns(),pid=proc.pid,threads=threads,names=names,raw=views))
        except (FileNotFoundError,ProcessLookupError):
            pass
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            pass
    if proc.returncode or len(samples)<2:
        raise RuntimeError('QEMU failed or task masks unavailable')
    return samples

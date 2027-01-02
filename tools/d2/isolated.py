#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Audit Python replay. No child processes, network, or reads from the source workspace."""
import os
from pathlib import Path
import runpy
import sys

if not sys.flags.isolated or not sys.flags.no_site or not sys.dont_write_bytecode:
    raise SystemExit("use python3 -IBS isolated.py EVIDENCE from an empty directory")
root = Path(sys.argv[1]).resolve(strict=True)
out = Path.cwd().resolve()
if out.is_relative_to(root) or list(out.iterdir()):
    raise SystemExit("output must be a new empty directory outside the evidence")
script = root/"tools/d2/replay_d2.py"
sys.argv = [str(script), str(root), "--output", str(out)]
stdlib = Path(os.__file__).resolve().parent
interpreter = Path(sys.executable).resolve()
allowed = {out/"recomputed.json", out/"receipt.json"}
seen = set()


def audit(event, args):
    if event.startswith(("socket.", "subprocess.", "os.exec", "os.spawn", "os.fork", "os.posix_spawn",
                         "os.system", "os.remove", "os.rename", "os.link", "os.symlink", "os.mkdir")):
        raise RuntimeError(event)
    if event not in ("open", "os.listdir", "os.scandir", "os.chmod") or isinstance(args[0], int):
        return
    name = Path(args[0] or ".").resolve()
    if name in allowed or (name == out and event in ("os.listdir", "os.scandir")):
        return
    if event == "os.chmod" or (event == "open" and args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC)):
        raise RuntimeError("unexpected write " + str(name))
    if name.is_relative_to(root):
        seen.add(name)
    elif name != interpreter and not name.is_relative_to(stdlib):
        raise RuntimeError("unexpected read " + str(name))


sys.addaudithook(audit)
runpy.run_path(str(script), run_name="__main__")
print("Distinct evidence paths read or enumerated", len(seen))

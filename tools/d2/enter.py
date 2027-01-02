# SPDX-License-Identifier: BSD-3-Clause
"""GDB exec-wrapper in the observer VM. No helper, shell or /proc in the target."""
import json
import os
import sys

root, exe, *args = sys.argv[1:]
with open("/plan.json") as f:
    plan = json.load(f)
if root not in ("/target", "/negative") or not exe.startswith(root + plan["cwd"] + "/"):
    raise SystemExit("wrong target")
exe = exe[len(root):]
if exe not in [plan["binding"]["A"]["files"][k]["path"] for k in ("client", "cwebp")]:
    raise SystemExit("wrong consumer")
env = dict(v.split("=", 1) for v in plan["env"])
os.chroot(root)
os.chdir(plan["cwd"])
os.execve(exe, [exe, *args], env)

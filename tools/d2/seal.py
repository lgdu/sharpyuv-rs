#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Seal the preserved observations and verification code before computing a report."""
import argparse
from pathlib import Path
import shutil
import sys
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import HERE, MODELS, RULES, digest, plan_for, read, require, tree
from replay_d2 import evidence
from upstream import write


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--x86-parent", type=Path, required=True)
    parser.add_argument("--arm-parent", type=Path, required=True)
    for model in MODELS:
        parser.add_argument("--"+model, dest=model, type=Path, required=True)
    args = parser.parse_args()
    root = args.output.resolve()
    root.mkdir()
    for arch, parent in (("aarch64", args.arm_parent), ("x86_64", args.x86_parent)):
        shutil.copytree(parent, root/"parents"/arch, symlinks=True)
    for model, arch in MODELS.items():
        job = vars(args)[model]
        raw = job/"raw"
        require(read(raw/"plan.json") == plan_for(root/"parents"/arch, model), "M1 plan drift")
        origins = read(raw/"vm.json")["files"]
        require(digest(job/"boot.cpio") == origins[str((job/"boot.cpio").resolve())], "initramfs drift")
        require(read(raw/"image.json") == tree(job/"initrd"), "staged files changed")
        require("D2 exit=0" in (raw/"console.log").read_text(), "incomplete guest")
        shutil.copytree(raw, root/"raw"/model, symlinks=True)
    for folder in ("d1", "d2"):
        destination = root/"tools"/folder
        destination.mkdir(parents=True)
        for name in (HERE.parent/folder).iterdir():
            if name.is_file() and (name.suffix == ".py" or name.name == "init"):
                shutil.copyfile(name, destination/name.name)
    for file in root.rglob("*"):
        if not file.is_symlink() and file.is_file():
            file.chmod(file.stat().st_mode & 0o555)
    write(root/"manifest.json", evidence(root))
    write(root/"seal.json", dict(manifest=digest(root/"manifest.json"), rules=RULES,
          batch=uuid.uuid4().hex, interpreter=digest(sys.executable), python=sys.version,
          tools=tree(root/"tools"), plans={m:digest(root/"raw"/m/"plan.json") for m in MODELS}))
    print("Sealed", digest(root/"manifest.json"))


if __name__ == "__main__":
    main()

# SPDX-License-Identifier: BSD-3-Clause
"""Linux tracefs descriptions for the sealed SharpYUV test binaries in the guest."""
from pathlib import Path

CONVERT = 'SharpYuvConvert'
OPTIONS = CONVERT+'WithOptions'
INIT = 'SharpYuvInit'
PRESET = 'SharpYuvGetConversionMatrix'
COMPUTE = 'SharpYuvComputeConversionMatrix'
OPTINIT = 'SharpYuvOptionsInitInternal'
VERSION = 'SharpYuvGetVersion'
API = (CONVERT, OPTIONS, INIT, PRESET, COMPUTE, OPTINIT, VERSION)
INTS = (3, 4, 5, 7, 9, 11, 12, 13, 14)


def definitions(arch, host, symbols):
    arm = arch == 'aarch64'
    args = (['%x'+str(i) for i in range(8)] + ['$stack'+str(i) for i in range(8)] if arm else
            ['%di','%si','%dx','%cx','%r8','%r9'] + ['$stack'+str(i) for i in range(1,11)])
    caller = '%x30' if arm else '$stack0'
    result = {}
    for idx, sym in enumerate(symbols):
        fn = sym['fn']
        loc = f"{host}{sym['path']}:0x{sym['offset']:x}"
        suffix = f" caller={caller}:x64"
        if fn in (CONVERT, OPTIONS):
            for i, arg in enumerate(args):
                suffix += f" a{i}={arg}:" + ('s32' if i in INTS else 'x64')
            mat = args[15]
            if fn == OPTIONS:
                suffix += f" tf=+8({mat}):s32"
                mat = f'+0({mat})'
            suffix += f" mat={mat}:x64"
            for i in range(12):
                suffix += f" m{i}=+{i*4}({mat}):s32"
        elif fn in (INIT, PRESET, OPTINIT, COMPUTE):
            suffix += f" a0={args[0]}:x64"
            if fn in (COMPUTE, OPTINIT):
                suffix += f" a1={args[1]}:x64"
        key = 'grid_in'+str(idx)
        result[key] = f'p:grid/{key} {loc}'+suffix
        if fn in API:
            key = 'grid_out'+str(idx)
            suffix = '' if fn in (INIT, COMPUTE) else ' value=$retval:'+('x64' if fn==PRESET else 's32')
            result[key] = f'r:grid/{key} {loc}'+suffix
    return result

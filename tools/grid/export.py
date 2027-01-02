# SPDX-License-Identifier: BSD-3-Clause
"""Presentation only. Read the completed verdict and export lossless per-grid CSV views."""
import csv
import json
from contextlib import ExitStack
from pathlib import Path
import sys


def export(report, out):
    data = json.loads(report.read_bytes())
    with ExitStack() as files:
        def table(name, header):
            f = files.enter_context((out/(name+'.csv')).open('x',newline=''))
            writer = csv.writer(f,lineterminator='\n')
            writer.writerow(header.split())
            return writer.writerow
        prefix = 'arch grade run stage phase ndebug '
        summary = table('coverage',prefix+'entry expected started returned successful valid_outputs '
                        'provider_entries inner_delegations missing duplicates first_difference '
                        'stream_sha256 inputs_sha256 exe_sha256 observed_file_sha256')
        request = table('requests',prefix+'request input_bits output_bits layout transfer entry started '
                        'return written output_offset input_sha256 block_sha256 y_sha256 u_sha256 v_sha256 '
                        'provider_entry_event provider_return_event provider_return delegated kernel '
                        'kernel_events preserve_events')
        negative = table('controls',prefix+'fault reason')
        for vm,group in sorted(data['groups'].items()):
            arch,grade = vm.split('-')
            for uid,run in sorted(group['runs'].items()):
                if 'requests' not in run:
                    continue
                base = [arch,grade,uid,run['stage'],run['phase'],int(run['client']=='ndebug')]
                for name,c in sorted(run['counts_by_entry'].items()):
                    summary(base+[name,data['expected'][name],c['started'],c['returned'],c['successful'],
                                  c['outputs'],c['observed'],c['delegated'],len(run['missing']),
                                  len(run['duplicates']),run['first_difference'],run['sha256'],
                                  run['inputs'],run['exe'],run['binding']['sha256']])
                for row in run['requests']:
                    seq,entry,started,returned,written,rgb,block,y,u,v,probe = row
                    key = data['roster'][seq-1]
                    if key[0]!=seq or key[-1]!=entry:
                        raise ValueError('request key')
                    request(base+key+[started,returned,written,240+1608*(seq-1),rgb,block,y,u,v]
                            +(probe or [None]*len(data['probe_columns'])))
                for name,reason in sorted(group['controls'].get(uid,{}).items()):
                    negative(base+[name,reason])


if __name__=='__main__':
    export(*(Path(a) for a in sys.argv[1:]))

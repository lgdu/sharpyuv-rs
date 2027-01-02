# SPDX-License-Identifier: BSD-3-Clause
"""Independent minimum scope, including the cases not covered by the photo lock."""
from collections import Counter
from planes import need
from roster import NAMES

BOUNDARY=['1x1','4x2','3x17','17x3','4x4','5x5']
GROUPS=['gradient','alpha','clear','hidden','hidden2','stripes','redblue','large','solid','line',
        'scan1','scan2','scan3','4x5','5x4','15x15','16x17','17x17','31x31','32x33','33x33']
SUBSET=['gallery1','stripes','redblue','gradient','hidden']

def scope(grade,rollback):
    dynamic=grade!='S1'
    entries=['convert','explicit','encode']+(['cwebp'] if dynamic else [])
    required=[]
    for name in (['gallery1','5x5','4x2'] if rollback else NAMES+BOUNDARY+GROUPS):
        required.extend((name,e,'main',1) for e in entries)
    for name in (['5x5','4x2'] if rollback else BOUNDARY):
        required.append((name,'options','main',1))
        if dynamic:
            required.append((name,'cwebp','noasm',1))
    required.extend(('log100','options',m,1) for m in ['log','logwide'])
    if not rollback:
        for e in entries[2:]:
            required.extend((n,e,m,1) for n in SUBSET for m in ['q30','q95','m0','m6','mt','exact'])
            required.append(('5x5',e,'off',1))
        required.extend(('5x5','encode',m,1) for m in ['ready','compat','lossless'])
        required.extend(('5x5','encode','main',r) for r in [2,3])
        required.extend(('5x5',e,'off',1) for e in ['rgb','rgba'])
        required.extend(('5x5','convert',m,1) for m in ['bt601','bt709','bgra'])
        required.extend((n,'convert','wide',1) for n in ['large','33x33','gradient','5x5'])
        required.extend((n,'convert','main',1) for n in ['copy','wrong'])
    need(len(set(required))==len(required),'rule collision')
    return set(required)

def verify_group(grade,rows,rollback=False):
    required=scope(grade,rollback)
    count=Counter((c['sample'],c['entry'],c['config'],c['repeat']) for c in rows)
    need(set(count)==required and all(n==1 for n in count.values()),'request set')
    for c in rows:
        direct=c['entry'] in ('convert','options')
        bypass=c['config'] in ['off','lossless','ready'] or min(c['width'],c['height'])<4
        need(c['hit']==int(direct or not bypass),'size/bypass rule')
        need(c['params']['quality']=={'q30':30,'q95':95}.get(c['config'],75)
             and c['params']['method']=={'m0':0,'m6':6}.get(c['config'],4)
             and c['params']['exact']==int(c['config']=='exact')
             and c['params']['threads']==int(c['config']=='mt')
             and c['params']['sharp']==int(c['config'] not in ('compat','off'))
             and c['params']['lossless']==int(c['config']=='lossless')
             and c['params']['preprocessing']==(4 if c['config']=='compat' else 0),'parameter delta')
    return len(required)

# SPDX-License-Identifier: BSD-3-Clause
"""Only the stale series is a negative. It is never a performance sample."""
def schedule(b,g):
    jobs=[]
    for stage in ['A','B','swap' if g=='S1' else 'rollback']:
        p='B' if stage=='B' else 'A'
        for phase,mode in [('F0','one'),('F0','zero'),('F0','one'),('F0','known'),('F1','series'),('F2','series')]:
            who='client' if mode in ('one','zero') else 'webp'
            obj=b[p if g=='S1' else 'shared'][who]
            uid=f'{len(jobs):03}-{stage}-{phase}-{mode}'
            cwd=b['cwd']
            out=cwd+'/out/'+uid
            args=[mode,cwd+'/upstream/4x2.rgba',out+'/planes'] if who=='client' else [
                mode,'valid',cwd+'/inputs/trio.rgba',out]
            jobs.append(dict(id=uid,stage=stage,mode=mode,phase=phase,who=who,provider=p,
                             entry='cal' if who=='client' else 'encode',argv=[obj['path'],*args],exe=obj['sha256']))
    return jobs

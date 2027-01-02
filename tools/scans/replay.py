# SPDX-License-Identifier: BSD-3-Clause
"""One empty-directory pass. Only the decoder, Python runtime and closed inputs are readable."""
import json
import sys
from pathlib import Path
import os

here=Path(__file__).resolve().parent
e=here.parent
sys.path[:0]=[str(here),str(e/'tools/matrix')]
from sites import ARCHES, GRADES, PARENT, RECEIPT, read, need, put, sha


def isolate():
    cwd=Path.cwd()
    need(sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode and __debug__
         and not list(cwd.iterdir()) and not cwd.is_relative_to(e),'empty directory and -IBS required')
    std=Path(os.__file__).resolve().parent
    runtime={Path(p).resolve() for p in (sys.executable,'/lib/x86_64-linux-gnu/libc.so.6',
                                       '/lib64/ld-linux-x86-64.so.2')}
    def audit(name,args):
        if name.startswith(('os.exec','os.fork','os.spawn','os.posix_spawn','os.system','subprocess.',
                            'socket.','os.rename','os.link','os.symlink','os.chmod','os.remove')):
            raise RuntimeError(name)
        if name=='ctypes.dlopen' and args[0]:
            need(Path(args[0]).resolve()==e/'decoder.so','external decoder')
        if name not in ('open','os.listdir','os.scandir') or isinstance(args[0],int):
            return
        file=Path(args[0] or '.').resolve()
        if name=='open' and args[2] & (os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC):
            need(file==cwd/'report.json','unexpected write '+str(file))
        else:
            need(file.is_relative_to(e) or file.is_relative_to(std) or file in runtime,
                 'unexpected read '+str(file))
    sys.addaudithook(audit)


def integrity():
    seal=read(e/'seal.json')
    need(seal['manifest']==sha(e/'manifest.json') and seal['approval']==sha(e/'approval.json'),'seal')
    manifest=read(e/'manifest.json')
    paths=[]
    for f in e.rglob('*'):
        need(not f.is_symlink(),'link in evidence')
        if f.is_file():
            need(f.stat().st_mode & 0o222==0,'writable inputs '+str(f))
            if f not in (e/'manifest.json',e/'seal.json'):
                rel=str(f.relative_to(e))
                paths.append(rel)
                need(manifest.get(rel)==[f.stat().st_size,sha(f)],'object mismatch '+rel)
    need(len(paths)==seal['files'] and sorted(paths)==sorted(manifest),'missing evidence')
    approval=read(e/'approval.json')
    parent=read(e/'parent.json')
    receipt=read(e/'p0.json')
    need(sha(e/'parent.json')==PARENT==approval['parent']==receipt['manifest']
         and sha(e/'p0.json')==RECEIPT==approval['receipt'] and receipt['verdict']=='pass'
         and receipt['first']==receipt['replay'] and not receipt['differences'],'P0 chain')
    need(sys.version==approval['python'],'Python version')
    for name in [sys.executable,'/lib/x86_64-linux-gnu/libc.so.6','/lib64/ld-linux-x86-64.so.2']:
        need(sha(Path(name))==approval['binaries'][name],'runtime '+name)
    for name,obj in approval['approved'].items():
        need(manifest[name]==obj,'approval mismatch '+name)
        if name in ('parent.json','p0.json') or name.startswith(('scans/','locations/','checks/','adapter/','expected/')):
            continue
        old=name
        if name.startswith('prior/'):
            old=name[6:] if name.startswith('prior/expected/') else 'raw/'+name[6:]
        if name in ('tools/matrix/batch.py','tools/matrix/guest.py'):
            need(obj==manifest['scans/'+Path(name).name],'observer source')
            continue
        if name.endswith('.p0'):
            old=name[:-3]+'.py'
        need(parent.get('matrix/'+old)==obj,'unbound parent '+name)
    stamps=[approval['time']]
    for name in ('before','qualified','after'):
        f=read(e/(name+'.json'))
        need(f['approval']==seal['approval'] and f['binaries']==approval['binaries']
             and f['python']==approval['python'] and f['exe']==sys.executable,'tool drift')
        stamps.append(f['time'])
    need(stamps==sorted(stamps) and stamps[-1]<seal['closed'],'freeze order')
    for a in ARCHES:
        src='/workspace/m2/'+('arm3' if a=='aarch64' else 'has3')+'/initrd/usr/bin/'
        for g in GRADES:
            label=a+'-'+g
            need(receipt['groups'][label]['compatibility']=='pass','P0 grade')
            for i,(mode,folder) in enumerate([('screen','screen'),('scan','raw')]):
                root=e/folder/label
                m=read((root/'results' if i==0 else root)/'machine.json')
                boot=read(e/'boots'/mode/(label+'.json'))
                vm=read(root/'vm.json')
                cmd=vm['command']
                need(stamps[i+1]<vm['started']<vm['ended']<stamps[i+2],'boot order')
                need(boot['vm']==sha(root/'vm.json') and m['plan']==boot['plan']==vm['plan']
                     and boot['boot']==vm['files'][cmd[cmd.index('-initrd')+1]],'boot identity')
                for k in (cmd[0],cmd[cmd.index('-kernel')+1]):
                    need(approval['binaries'][k]==vm['files'][k],'kernel or qemu')
                need(m['gdb']==approval['binaries'][src+'gdb'] and boot['files']=={
                      'usr/bin/python3':approval['binaries'][src+'python3'],
                      'guest.py':sha(e/'tools/matrix/guest.py'),'init':sha(e/'tools/matrix/init')},
                      'guest version')


if __name__=='__main__':
    isolate()
    integrity()
    from review6 import review
    report=review(e)
    with Path('report.json').open('x') as f:
        json.dump(report,f,sort_keys=True,separators=(',',':'),ensure_ascii=False)
        f.write('\n')
    for label,value in report['groups'].items():
        print(label,value['conversions'],value['passes'],value['distribution'],flush=True)

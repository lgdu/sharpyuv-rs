# SPDX-License-Identifier: BSD-3-Clause
"""Quick deterministic tests. Real machine traces are checked separately during replay."""
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

tools=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(tools/d) for d in ('fault','matrix','d1','static')]
import spec
import check
import controls
import result


class FaultChecks(unittest.TestCase):
    def test_alpha_is_per_image(self):
        def validate(images):
            result.input_triplet(b''.join(images),[spec.sha(image) for image in images])
        images=[bytearray([k,2,3,65+(13*i+41*k)%191][n] for i in range(25) for n in range(4))
                for k in range(3)]
        self.assertIn(255,images[2][3::4])
        validate(images)
        images[1][3::4]=b'\xff'*25
        with self.assertRaisesRegex(ValueError,'partial alpha'):
            validate(images)

    def test_independent_cases(self):
        apps={k:dict(path='/'+k,sha256=k) for k in ('client','webp','direct')}
        b=dict(cwd='/client',shared=apps,A=apps,B=apps)
        for grade in ('D1','D2','S1'):
            jobs=spec.schedule(b,grade)
            self.assertEqual(len(jobs),52 if grade=='S1' else 71)
            for stage in sorted({j['stage'] for j in jobs}):
                plan=[(j['phase'],j['entry'],j['mode']) for j in jobs if j['stage']==stage]
                controls.independent(stage,plan,plan)
                controls.missing(stage,plan,plan)
                bad=list(plan)
                bad[bad.index(('FI','encode','external'))]=('FI','encode','allocation')
                with self.assertRaisesRegex(ValueError,'duplicate'):
                    controls.independent(stage,bad,bad)

    def test_direct_reject_needs_actual_failure(self):
        j=dict(entry='options',mode='invalid',who='direct')
        a=dict(id=2,pid=5,entry='options',matrix=67,
               args=[1,2,3,4,20,8,10,5,35,3,44,3,9,5,5,68])
        z=dict(id=2,pid=5,result=0,storage='a5'*43)
        self.assertTrue(check.status(j,2,a,z,5))
        for changes,reason in ((dict(result=1),'caller return'),(dict(storage='00'*43),'output state')):
            with self.assertRaisesRegex(ValueError,reason):
                check.status(j,2,a,dict(z,**changes),5)
        a['args'][12]=8
        with self.assertRaisesRegex(ValueError,'direct arguments'):
            check.status(j,2,a,z,5)

    def test_fault_point_is_specific(self):
        event=dict(ns=5,tid=31,pc=88,sp=55)
        fault=dict(event,ns=6,kind='allocation',request=2,register='rdi',before=75,after=2**64-1)
        def validate(record):
            check.treatment(record,'allocation','rdi',75,2**64-1,event,8)
        validate(fault)
        for change in [dict(tid=14),dict(ns=9),dict(pc=89),dict(before=72),
                       dict(kind='external'),dict(request=3)]:
            with self.assertRaisesRegex(ValueError,'wrong fault'):
                validate(dict(fault,**change))

    def test_wrong_output(self):
        with TemporaryDirectory() as tmp:
            folder=Path(tmp)
            (folder/'files').mkdir()
            j=dict(entry='encode')
            def verify(failure):
                return check.output(j,2,folder,dict(bytes=0),failure,b'',None)
            self.assertEqual(verify(True),(None,None))
            path=folder/'files/2.bin'
            path.touch()
            with self.assertRaisesRegex(ValueError,'empty or truncated'):
                verify(False)
            for content in (b'',b'stale'):
                path.write_bytes(content)
                with self.assertRaisesRegex(ValueError,'failure output'):
                    verify(True)

    def test_original_must_match(self):
        data=bytes(range(68))
        controls.planes([(data,None)]*3)
        corrupted=controls.changed(data,25)
        with self.assertRaisesRegex(ValueError,'plane U'):
            controls.compare('explicit',(corrupted,None),(data,None))
        with self.assertRaisesRegex(ValueError,'decoded RGBA'):
            controls.compare('encode',(data,b'abc'),(data,b'bad'))

    def test_do_not_merge_error_mechanisms(self):
        t=dict(argv=['webp','encode','valid'],events=[{}],treatments=[])
        self.assertEqual(result.observed(t),('F1','encode','normal'))
        for k in ('allocation','external'):
            self.assertEqual(result.observed(dict(t,treatments=[dict(kind=k)])),('FI','encode',k))
        self.assertEqual(result.observed(dict(t,events=[])),('F2','encode','normal'))

    def test_no_recovery_credit_across_jobs(self):
        rows=[dict(id=i,result=int(i!=2),job='wrong' if i==3 else 'right',
                   mode='invalid',error=None,decoded=None) for i in (1,2,3)]
        with self.assertRaisesRegex(ValueError,'recovery association'):
            result.stats(rows)


if __name__=='__main__':
    unittest.main()

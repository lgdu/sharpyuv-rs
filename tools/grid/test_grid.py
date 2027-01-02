# SPDX-License-Identifier: BSD-3-Clause
"""Small, offline regression tests. The sealed VM campaign supplies the real positive samples."""
import itertools
from pathlib import Path
import sys
import unittest

tools = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(tools/d) for d in ('grid','','d1','static')]
import cases
import observed
import result
import spec
import c_grid


class Checks(unittest.TestCase):
    def test_all_paths_and_duplicate(self):
        for grade in spec.ROOTS:
            stages = ['A','B'] if grade=='S1' else ['A','B','rollback']
            keys = list(itertools.product(stages,['F1','F2'],spec.CLIENTS))
            keys.extend(('baseline','F2',name) for name in spec.CLIENTS)
            result.coverage(keys,grade)
            with self.assertRaisesRegex(ValueError,'missing B/F2/ndebug'):
                result.coverage([k for k in keys if k!=('B','F2','ndebug')],grade)
            with self.assertRaisesRegex(ValueError,'extra A/F1/assertions'):
                result.coverage(keys+keys[:1],grade)

    def test_same_count_changed_transfer(self):
        rows = spec.roster()
        cases.catalog(rows)
        rows[3][4] = rows[4][4]
        with self.assertRaisesRegex(ValueError,'independent roster'):
            cases.catalog(rows)

    def test_active_pixels_and_padding_are_distinct(self):
        # 10-bit samples and negative pitches, first physical row is last logical row.
        key = [1,12,10,5,9,'SharpYuvConvertWithOptions']
        a = bytes(c_grid.BLOCK)
        for offset,why in ((4,'matrix request 1 coefficient 1'),(53,'Y request 1 x=2 y=12'),
                           (118,'Y padding request 1 byte 70'),(1062,'U request 1 x=0 y=6'),
                           (1328,'V request 1 x=0 y=6')):
            b = bytearray(a)
            b[offset] ^= 1
            with self.assertRaisesRegex(ValueError,why):
                cases.same(a,b,key)

    def test_no_reused_report_for_empty_trace(self):
        with self.assertRaisesRegex(ValueError,'incomplete call log'):
            c_grid.verify([],bytes(c_grid.PRESETS+1152*c_grid.BLOCK))

    def test_input_cannot_be_reconstructed(self):
        with self.assertRaisesRegex(ValueError,'short input'):
            cases.pixels(b'',16,5)
        with self.assertRaisesRegex(ValueError,'actual RGB'):
            cases.pixels(bytes(spec.INPUT_SIZE),8,1)

    def test_ledger_needs_each_binding(self):
        config = {'grid_in1':{'id':21},'grid_out1':{'id':22}}
        changes = [[1,'register','grid_in1',21],[2,'register','grid_out1',22],
                   [3,'unregister','grid_in1',21],[4,'unregister','grid_out1',22]]
        observed.ledger(changes,config)
        with self.assertRaisesRegex(ValueError,'unregister grid_out1/22'):
            observed.ledger(changes[:-1],config)
        with self.assertRaisesRegex(ValueError,'residual probes'):
            observed.clean(dict(tracing='0',definitions='p:grid/grid_in1',profile='',enabled=''))

    def test_reject_missing_return(self):
        key = list(map(str,spec.roster()[0]))
        rows = [key+['call','1'],key+['output',str(c_grid.BLOCK)]]
        with self.assertRaisesRegex(ValueError,'missing return at 1'):
            c_grid.verify(rows,b'')


if __name__=='__main__':
    unittest.main()

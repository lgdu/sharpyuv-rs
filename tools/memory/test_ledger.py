# SPDX-License-Identifier: BSD-3-Clause
"""Small synthetic tests. The integration review also mutates captured events."""
import unittest

import ledger


def events(sizes):
    return ([('m', 123, n, i) for i,n in enumerate(sizes,1)] +
            [('f', 243, 0, i) for i in range(1,len(sizes)+1)])


def row(ops, provider='P1', phase=2):
    return ledger.reconcile(provider,'x86_64',phase,5,5,ops,(100,300))


class TestMemory(unittest.TestCase):
    def setUp(self):
        self.sizes = [72,24,18,24,24,18,18,18] + [24,24,18,18]*4
        self.ops = events(self.sizes)

    def test_odd_width_peak_and_staging(self):
        after = row(self.ops)
        before = row(events([75]+self.sizes),'P0')
        self.assertEqual(after['core'],552)
        self.assertEqual(after['adapter'],0)
        self.assertEqual(before['core'],after['core'])
        self.assertEqual(before['temporary']-after['temporary'],75)

    def test_rejects_staging_even_outside_peak(self):
        extra = events([75])
        with self.assertRaisesRegex(ValueError,'pipeline shape'):
            row(extra+self.ops)

    def test_oversized_or_misplaced(self):
        for bad in ([73]+self.sizes[1:],self.sizes[::-1]):
            with self.assertRaisesRegex(ValueError,'allocation sequence'):
                row(events(bad))
        with self.assertRaisesRegex(ValueError,'lifetime peak'):
            row(events(self.sizes[:1])+events(self.sizes[1:]))

    def test_unknown_pointer(self):
        for ops,msg in [(self.ops[:-1],'unfreed'),(self.ops[1:],'unknown free'),
                        (self.ops[:1]+self.ops,'duplicate'),([('r',123,72,1)],'unknown allocator')]:
            with self.assertRaisesRegex(ValueError,msg):
                row(ops)

    def test_rejection_is_not_a_successful_allocation(self):
        failure = [('m',123,72,0)]
        self.assertEqual(row(failure,phase=3)['temporary'],0)
        with self.assertRaisesRegex(ValueError,'injection target'):
            row(failure)
        with self.assertRaisesRegex(ValueError,'injection target'):
            row(events([72]),phase=3)

    def test_exec_segment_is_half_open(self):
        for pc in (99,300):
            with self.assertRaisesRegex(ValueError,'foreign allocation site'):
                row([('m',pc,72,1)]+self.ops[1:])


if __name__=='__main__':
    unittest.main()

"""Hold the record of the engine after stage S1b, and the rule for who may write it.

Invariants:

1. The recorder refuses a checkout whose ``tools`` tree is not the named one, a named commit
   with another tree, a working tree that is not clean, and a folder that is not empty.
"""

from __future__ import annotations

from subprocess import CalledProcessError
from unittest import TestCase

import precision_record as record


class RecorderTests(TestCase):
    """Only a clean checkout of the named ``tools`` tree may write the record, and only once."""

    def test_each_wrong_state_is_refused_and_the_right_one_is_not(self) -> None:
        """Another tree at HEAD or at the named commit, a changed file and a present file each stop the recorder."""
        tree, other = record.ENGINE_TREE, '0' * 40
        self.assertIsNone(record.refusal(tree, tree, '', []))
        for state, said in (((other, tree, '', []), 'tools folder of this checkout'),
                            ((tree, other, '', []), 'tools folder of commit'),
                            ((tree, tree, ' M tools/risk_engine/facts.py', []), 'not clean'),
                            ((tree, tree, '?? scratch.txt', []), 'not clean'),
                            ((tree, tree, '', ['MANIFEST.json']), 'never written over')):
            with self.subTest(state=state):
                self.assertIn(said, record.refusal(*state) or '')

    def test_the_checkout_state_is_read_from_git(self) -> None:
        """The recorder reads two tree names, the status and the folder; the named commit has the named tree."""
        try:
            head, named, status, present = record.checkout_state()
        except CalledProcessError:  # A shallow clone does not hold the named commit.
            self.skipTest('1 check skipped: the named engine commit is not in this clone, so its tree cannot be read')
        self.assertEqual((len(head), named), (40, record.ENGINE_TREE))
        self.assertIsInstance(status, str)
        self.assertEqual(present, sorted(present))

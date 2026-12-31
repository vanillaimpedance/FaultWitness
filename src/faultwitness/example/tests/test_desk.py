import unittest

from desk import may_share, select, visible


class Desk(unittest.TestCase):
    def test_receipt_weak(self):
        current = select(8, {"run": 8, "title": "May"})
        self.assertEqual(current["title"], "May")

    def test_receipt_strong(self):
        stale = select(8, {"run": 7, "title": "May"})
        self.assertIsNone(stale)

    def test_cutoff_weak(self):
        seen = bulletins(10, [("delayed", 7, 12)])
        self.assertIn("open", seen)

    def test_cutoff_strong(self):
        later = [("delayed", 7, 12), ("embargo", 11, 9)]
        revised = [("correction", 7, 13), ("revision", 12, 9)]
        history = [bulletins(10, more) for more in ([], later, revised)]
        self.assertEqual(history, [["open"], ["open"], ["open"]])

    def test_sharing_weak(self):
        both = may_share(True, True)
        self.assertTrue(both)

    def test_sharing_strong(self):
        table = [may_share(a, b) for a in (False, True) for b in (False, True)]
        self.assertEqual(table, [False, False, False, True])


def bulletins(now, more):
    events = [("open", 8, 10), *more]
    return [title for title, pub, receipt in events if visible(pub, receipt, now)]

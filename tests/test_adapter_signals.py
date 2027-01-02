import unittest
from faultwitness.project import settings

def adapter(source, files=None, selection="auto"):
    return settings({"src/tests.py": source.encode(), **(files or {})}, selection)[0]

class AdapterSignalTests(unittest.TestCase):
    def test_legacy_suite_factory(self):
        self.assertEqual(adapter("import unittest\nclass TestRoman(unittest.TestCase): pass\ndef test_suite():\n return unittest.defaultTestLoader.loadTestsFromTestCase(TestRoman)\n"), "unittest")
    def test_alias_suite_factory(self):
        self.assertEqual(adapter("from unittest import TestSuite as Suite\ndef test_suite(): return Suite()\n"), "unittest")
    def test_comment_not_framework(self):
        self.assertEqual(adapter("import unittest\n# do not use pytest in this suite\nclass T(unittest.TestCase): pass\n"), "unittest")
    def test_plain_test_named_suite_is_still_pytest(self):
        self.assertEqual(adapter("def test_suite(): assert 1==1\n"), "pytest")
    def test_pytest_import_is_signal(self):
        self.assertEqual(adapter("from pytest import fixture\n"), "pytest")
    def test_non_python_note_is_not_signal(self):
        self.assertEqual(adapter("import unittest\nclass T(unittest.TestCase): pass\n", {"tests/README.md": b"pytest is another option"}), "unittest")
    def test_explicit_pytest_config_preserved(self):
        self.assertEqual(adapter("import unittest\n", {"pyproject.toml": b"[tool.pytest.ini_options]\nminversion='7'\n"}), "pytest")
    def test_explicit_selection_preserved(self):
        self.assertEqual(adapter("import pytest\n", selection="unittest"), "unittest")
    def test_conftest_remains_signal(self):
        self.assertEqual(adapter("import unittest\n", {"tests/conftest.py": b""}), "pytest")
    def test_standalone_async_test(self):
        self.assertEqual(adapter("async def test_async(): pass\n"), "pytest")
    def test_rebound_import_is_not_proven_factory(self):
        self.assertEqual(adapter("import unittest\nunittest = other\ndef test_suite(): return unittest.TestSuite()\n"), "pytest")
    def test_rebound_alias_is_not_proven_factory(self):
        self.assertEqual(adapter("from unittest import TestSuite as Suite\nfrom something import Suite\ndef test_suite(): return Suite()\n"), "pytest")

if __name__=="__main__":unittest.main()

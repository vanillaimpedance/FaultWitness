import ast
import unittest

from faultwitness.mutations import apply, generate


class Mutations(unittest.TestCase):
    def test_positions(self):
        text = '''class A:
    def f(self, возраст=18, flag=True):
        """not True + 8"""
        def inner(seq,i):
            if i not in seq:
                raise ValueError()
            if flag and not i:
                return seq[i:3]
            return seq[i]
        n = возраст + 1; n = n + 2
        n = возраст + 1; n = n + 2
        return (возраст
                >= 18 or n == 4) and False  # keep me
'''.replace("\n", "\r\n")
        inputs = {"a.py": text, "b.py": text, "lib/tests.py": text, "vendor/x.py": text}
        edits, _ = generate(inputs, "snapshot")
        self.assertEqual(len(edits), len({m["id"] for m in edits}))
        self.assertEqual({m["file"] for m in edits}, {"a.py", "b.py"})
        self.assertTrue(
            {
                "arithmetic",
                "number",
                "boundary",
                "equality",
                "logic",
                "boolean",
                "index",
                "slice",
                "default",
                "exception",
                "condition",
                "negation",
                "membership",
                "return",
            }
            <= {m["operator"] for m in edits}
        )
        self.assertIn("A.f.inner", {m["function"] for m in edits})
        raw = text.encode()
        changes = set()
        for m in edits:
            result = apply(raw, m)
            compile(result, m["file"], "exec")
            self.assertIn(b'"""not True + 8"""', result)
            self.assertIn(b"# keep me\r\n", result)
            self.assertEqual(result, raw[: m["start"]] + m["after"].encode() + raw[m["end"] :])
            self.assertEqual(raw[m["start"] : m["end"]].decode(), m["before"])
            changes.add((m["file"], ast.dump(ast.parse(result))))
            with self.assertRaises(ValueError):
                apply(b"\n" + raw, m)
        self.assertEqual(len(changes), len(edits))
        self.assertEqual(len([m for m in edits if m["operator"] == "arithmetic"]), 8)

    def test_annotated(self):
        edits, _ = generate({"a.py": "def same(x): return x and x\n"}, "snapshot")
        logical = next(m for m in edits if m["operator"] == "logic")
        self.assertEqual(logical["annotation"], "SUSPECTED_EQUIVALENT")
        self.assertTrue(logical["hint"])

    def test_concat(self):
        edits, skipped = generate(
            {
                "a.py": """def join(a,b,c:str):
    x = "str"
    return (a+b, x+a, c+b, 'text'+a, 2+3, [1]+[2], f'{a}'+b)
"""
            },
            "s",
        )
        self.assertEqual([m["before"] for m in edits if m["operator"] == "arithmetic"], ["+"])
        self.assertEqual(len(skipped), 6)

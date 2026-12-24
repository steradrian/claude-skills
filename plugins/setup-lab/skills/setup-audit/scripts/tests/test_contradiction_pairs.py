import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import contradiction_pairs as C  # noqa: E402

CORPUS = json.load(open(os.path.join(HERE, "contradiction_corpus.json"), encoding="utf-8"))


def pair(a, b, flows=None, ids=("u:0", "u:1")):
    rows = [{"id": ids[0], "text": a}, {"id": ids[1], "text": b}]
    got = C.candidates(rows, flows)
    return got[0] if got else None


class Normalise(unittest.TestCase):
    def test_markdown_case_and_plurals_reach_one_stem(self):
        want = C.normalise("style")
        for form in ("`style`", "Styles", "STYLING", "**style**", "'style'", "style="):
            self.assertEqual(C.normalise(form)[:1], want, form)
        self.assertEqual(C.normalise("className"), C.normalise("class name"))
        self.assertEqual(C.normalise("4px"), ["4", "px"])
        self.assertIn("hex", C.normalise("use #ff0000 here"))
        self.assertEqual(C.normalise("don't"), C.normalise("dont"))
        self.assertEqual(C.stem("matches"), C.stem("matching"))
        self.assertEqual(C.stem("summarize"), C.stem("summarised"))
        self.assertEqual(C.stem("committing"), C.stem("commit"))
        self.assertEqual(C.stem("classes"), C.stem("class"))


class Corpus(unittest.TestCase):
    def test_every_known_conflict_is_a_candidate(self):
        for case in CORPUS["conflicting"]:
            with self.subTest(case["from"]):
                got = pair(case["a"], case["b"])
                self.assertIsNotNone(got, f"not paired: {case['a']!r} / {case['b']!r}")
                if case["fidelity"]:
                    self.assertTrue(got["fidelity_relevant"], case["from"])

    def test_no_unrelated_pair_is_a_candidate(self):
        for case in CORPUS["unrelated"]:
            with self.subTest(case["a"]):
                self.assertIsNone(pair(case["a"], case["b"]))


class Pairs(unittest.TestCase):
    def test_spec_fidelity_and_crosses_are_labelled(self):
        got = pair("Treat the design spec as a guideline; adapt it to our components.",
                   "Match the Figma frame exactly, pixel for pixel.")
        self.assertIn("spec-fidelity", got["subjects"])
        got = pair("Give subagents a short brief and let them decide.", "Use 4px spacing from the tokens.")
        self.assertIn("delegationxdesign-values", got["subjects"])

    def test_descriptions_are_not_crossed(self):
        self.assertIsNone(pair("Spacing tokens: 4, 8, 12.", "Spawn one agent per file."))
        self.assertIsNotNone(pair("Use spacing tokens only.", "Spawn one agent per file."))

    def test_units_of_an_in_scope_flow_are_fidelity_relevant(self):
        flows = [{"flow": "cmd:user:fix-bugs", "in_scope": True,
                  "dispatches": [{"agent": "general-purpose"}]},
                 {"flow": "sk:user:other", "in_scope": False, "dispatches": []}]
        got = pair("Each fixer should keep the change small.", "Fix the root cause even when the change is large.",
                   flows, ids=("u:cmd:user:fix-bugs#002", "u:user-claude#040"))
        self.assertTrue(got["fidelity_relevant"])
        self.assertEqual(got["flows"], ["cmd:user:fix-bugs"])
        got = pair("Each fixer should keep the change small.", "Fix the root cause even when the change is large.",
                   flows, ids=("u:sk:user:other#002", "u:user-claude#040"))
        self.assertFalse(got["fidelity_relevant"])

    def test_main_reports_pairs_and_batches(self):
        import io
        import tempfile
        from contextlib import redirect_stderr, redirect_stdout
        with tempfile.TemporaryDirectory() as d:
            units = os.path.join(d, "u.jsonl")
            with open(units, "w", encoding="utf-8") as fh:
                for i, c in enumerate(CORPUS["conflicting"][:3]):
                    fh.write(json.dumps({"id": f"u:a#{i}", "text": c["a"]}) + "\n")
                    fh.write(json.dumps({"id": f"u:b#{i}", "text": c["b"]}) + "\n")
            out, err = io.StringIO(), io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                rc = C.main(["--units", units, "--out", os.path.join(d, "c.jsonl"), "--batch-size", "2"])
            self.assertEqual(rc, 0)
            self.assertRegex(out.getvalue(), r"\d+ candidate pairs \(\d+ fidelity-relevant\); \d+ batches of 2")


if __name__ == "__main__":
    unittest.main()

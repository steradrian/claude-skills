import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import plugin_costs as P  # noqa: E402


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as fh:
        fh.write(text)


class OfflineCosts(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="plugin-")

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_costs_from_files(self):
        write(os.path.join(self.d, "skills", "review", "SKILL.md"),
              "---\nname: review\ndescription: >-\n  Review the diff\n  by batches.\n---\n" + "b" * 400)
        write(os.path.join(self.d, "skills", "manual", "SKILL.md"),
              "---\nname: manual\ndescription: x\ndisable-model-invocation: true\n---\nbody\n")
        write(os.path.join(self.d, "agents", "builder.md"), "---\nname: builder\ndescription: \"Builds UI\"\n---\nbody")
        write(os.path.join(self.d, "extra", "fix.md"), "---\ndescription: fix\n---\n")
        write(os.path.join(self.d, ".claude-plugin", "plugin.json"), json.dumps({"name": "kit", "commands": "./extra"}))
        rows = {r["id"]: r for r in P.cost_rows("kit", "mk", self.d)}
        self.assertEqual(set(rows), {"sk:kit:review", "sk:kit:manual", "ag:kit:builder", "cmd:kit:fix"})
        self.assertEqual(rows["sk:kit:review"]["always_on_tokens"], (len("review") + len("Review the diff by batches.")) // 4)
        self.assertEqual(rows["sk:kit:review"]["on_invoke_tokens"], 400 // 4)
        self.assertEqual(rows["sk:kit:manual"]["always_on_tokens"], 0)
        self.assertFalse(rows["sk:kit:manual"]["model_invocable"])
        self.assertTrue(all(r["cost_method"] == P.METHOD for r in rows.values()))

    def test_missing_dir_is_an_error_not_zero_cost(self):
        """minor 5: a wrong installPath must not silently cost 0."""
        import contextlib
        import io
        with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
            code = P.main(["--plugin", "kit", "--marketplace", "mk", "--dir", os.path.join(self.d, "nope")])
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()

import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import instruction_files as I  # noqa: E402


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as fh:
        fh.write(text)


class Imports(unittest.TestCase):
    def setUp(self):
        self.home = os.path.realpath(tempfile.mkdtemp(prefix="instr-"))
        self.cfg = os.path.join(self.home, ".claude")

    def tearDown(self):
        shutil.rmtree(self.home, ignore_errors=True)

    def test_find_imports_skips_code_and_non_paths(self):
        text = ("See @design-rules.md and @~/.claude/x.md.\nmail a@b.com, npm @types/node\n"
                "`@not-this.md`\n```\n@nor-this.md\n```\n")
        toks = [t for _, t in I.find_imports(text) if I.is_path_like(t)]
        self.assertEqual(toks, ["design-rules.md", "~/.claude/x.md"])

    def test_recursive_cycle_safe_with_broken_and_references(self):
        write(os.path.join(self.cfg, "CLAUDE.md"), "@design-rules.md\n@~/.claude/legacy.md\n")
        write(os.path.join(self.cfg, "design-rules.md"), "@tokens.md\nSee [conv](notes/conv.md)\n")
        write(os.path.join(self.cfg, "tokens.md"), "@design-rules.md\n@CLAUDE.md\n")
        write(os.path.join(self.cfg, "notes", "conv.md"), "@never-followed.md\n")
        res = I.walk(I.roots_from(self.cfg, None, []), self.home)
        got = {os.path.relpath(f["path"], self.cfg): f["via"] for f in res["files"]}
        self.assertEqual(got, {"CLAUDE.md": "root", "design-rules.md": "import", "tokens.md": "import",
                               os.path.join("notes", "conv.md"): "reference"})
        self.assertEqual([b["token"] for b in res["broken"]], ["@~/.claude/legacy.md"])

    def test_agents_md_loads_only_without_a_claude_md(self):
        repo = os.path.join(self.home, "code", "api")
        write(os.path.join(self.home, "AGENTS.md"), "x\n")
        write(os.path.join(repo, "AGENTS.md"), "x\n")
        write(os.path.join(self.cfg, "CLAUDE.md"), "user level\n")
        skip = (os.path.join(self.cfg, "CLAUDE.md"),)
        both = [os.path.join(repo, "AGENTS.md"), os.path.join(self.home, "AGENTS.md")]
        self.assertEqual(I.fallback_agents_files(repo, self.home, skip), both)
        write(os.path.join(self.home, "code", "CLAUDE.md"), "x\n")      # one CLAUDE.md on the way is enough
        self.assertEqual(I.fallback_agents_files(repo, self.home, skip), [])
        self.assertEqual(I.fallback_agents_files(repo, self.home, skip, always=True), both)

    def test_depth_limit(self):
        for i in range(8):
            write(os.path.join(self.cfg, f"f{i}.md"), f"@f{i + 1}.md\n")
        res = I.walk([os.path.join(self.cfg, "f0.md")], self.home)
        self.assertEqual(max(f["depth"] for f in res["files"]), I.MAX_DEPTH)


if __name__ == "__main__":
    unittest.main()

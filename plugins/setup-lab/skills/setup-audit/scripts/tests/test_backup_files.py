import contextlib
import io
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import backup_files as B  # noqa: E402


def write(path, text="x\n"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


class BackupFiles(unittest.TestCase):
    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="backup-"))
        self.skills = os.path.join(self.root, "cfg", "skills")
        self.shared = os.path.join(self.root, "dotfiles", "review")
        write(os.path.join(self.skills, "own", "SKILL.md"))
        write(os.path.join(self.skills, "own", "node_modules", "x.js"))
        write(os.path.join(self.skills, ".DS_Store"))
        write(os.path.join(self.shared, "SKILL.md"))
        write(os.path.join(self.shared, "refs", "a.md"))
        os.symlink(self.shared, os.path.join(self.skills, "review"))

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def run_cli(self, *paths):
        out = os.path.join(self.root, "backup")
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            code = B.main(["--out-dir", out, *paths])
        got = []
        for name in ("files.txt", "links.txt"):
            with open(os.path.join(out, name), encoding="utf-8") as fh:
                got.append(fh.read().splitlines())
        return code, got[0], got[1]

    def test_symlinked_skill_is_listed_once_under_its_real_path(self):
        link = os.path.join(self.skills, "review")
        code, files, links = self.run_cli(self.skills, link, os.path.join(self.root, "missing"))
        want = [os.path.join(self.skills, "own", "SKILL.md"), os.path.join(self.shared, "SKILL.md"),
                os.path.join(self.shared, "refs", "a.md")]
        self.assertEqual((code, files), (0, sorted(p.lstrip("/") for p in want)))
        self.assertEqual(links, [f"{link}\t{self.shared}"])

    def test_link_loop_ends_and_broken_link_is_reported(self):
        os.symlink(self.skills, os.path.join(self.shared, "loop"))
        os.symlink(os.path.join(self.root, "gone"), os.path.join(self.skills, "dead"))
        code, files, links = self.run_cli(self.skills)
        self.assertEqual((code, len(files), len(links)), (1, 3, 3))


if __name__ == "__main__":
    unittest.main()

import contextlib
import hashlib
import io
import json
import os
import sys
import tarfile
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import backup_verify as B  # noqa: E402


class BackupVerify(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = self.tmp.name
        self.backup = os.path.join(d, "backup")
        os.makedirs(self.backup)
        self.a = os.path.join(d, "cfg", "CLAUDE.md")
        self.cj = os.path.join(d, "home", ".claude.json")
        for path, text in ((self.a, "# rules\n"), (self.cj, json.dumps({"mcpServers": {"x": {"command": "y"}},
                                                                         "tips": 1}))):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(text)
        self.files = [self.a, self.cj]

    def tearDown(self):
        self.tmp.cleanup()

    def make(self, manifest_override=None, extra_member=None):
        lines = []
        for f in self.files:
            digest = hashlib.sha256(open(f, "rb").read()).hexdigest()
            lines.append(f"{(manifest_override or {}).get(f, digest)}  {f.lstrip('/')}\n")
        with open(os.path.join(self.backup, "manifest.sha256"), "w", encoding="utf-8") as fh:
            fh.writelines(lines)
        with tarfile.open(os.path.join(self.backup, "config.tar.gz"), "w:gz") as tf:
            for f in self.files:
                tf.add(f, arcname=f.lstrip("/"))
            if extra_member:
                info = tarfile.TarInfo(extra_member)
                info.size = 3
                tf.addfile(info, io.BytesIO(b"xyz"))

    def run_cli(self):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            code = B.main(["--backup", self.backup, "--claude-json", self.cj])
        return code, open(os.path.join(self.backup, "verify.txt"), encoding="utf-8").read()

    def test_clean_backup_passes_without_extracting(self):
        self.make(extra_member=os.path.dirname(self.a).lstrip("/") + "/._CLAUDE.md")
        with open(self.cj, "w", encoding="utf-8") as fh:  # sessions rewrite everything but mcpServers
            fh.write(json.dumps({"mcpServers": {"x": {"command": "y"}}, "tips": 2}))
        code, text = self.run_cli()
        self.assertEqual(code, 0, text)
        self.assertTrue(text.rstrip().endswith("mismatches: 0"))
        self.assertIn("macos_metadata_members_ignored: 1", text)
        self.assertEqual(sorted(os.listdir(self.backup)), ["config.tar.gz", "manifest.sha256", "verify.txt"])

    def test_hash_and_mcp_mismatches_are_reported(self):
        self.make(manifest_override={self.a: "0" * 64})
        with open(self.cj, "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"mcpServers": {}}))
        code, text = self.run_cli()
        self.assertEqual(code, 1)
        self.assertIn("hash differs", text)
        self.assertIn("mcpServers differ", text)
        self.assertTrue(text.rstrip().endswith("mismatches: 2"))
        self.assertNotIn('"command"', text)


if __name__ == "__main__":
    unittest.main()

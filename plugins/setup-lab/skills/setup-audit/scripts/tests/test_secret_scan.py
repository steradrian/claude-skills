"""secret_scan.py with fake values only: none of these is a real credential."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import secret_scan as S  # noqa: E402

FAKE = {
    "anthropic-key": "sk-ant-api03-FAKEFAKEFAKEFAKEFAKE0000",
    "openai-key": "sk-proj-FAKEfakeFAKEfake00000000",
    "github-token": "ghp_FAKEfakeFAKEfake0000000000",
    "aws-access-key-id": "AKIAFAKEFAKEFAKE0000",
    "slack-token": "xoxb-0000-FAKE-fakefake",
    "jwt": "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJmYWtlLXVzZXIifQ.ZmFrZXNpZ25hdHVyZTAwMDA",
    "private-key": "-----BEGIN RSA PRIVATE KEY-----\nFAKEFAKE\n-----END RSA PRIVATE KEY-----",
    "credential-url": "postgres://app:FakePassw0rd@localhost:5432/db",
    "env-secret": "STRIPE_SECRET_KEY=fake_live_value_000000",
    "high-entropy": "Zq8Xv2Lm9Pw4Rt7Ky1Bn6Hd3Fs5Gj0Ac8Ee",
}


class SecretScan(unittest.TestCase):
    def test_each_kind_is_found_and_named(self):
        for kind, value in FAKE.items():
            kinds = [k for k, _a, _b in S.find(f"please check why {value} fails")]
            self.assertEqual(kinds, [kind], kind)

    def test_ordinary_text_is_not_flagged(self):
        text = ("commit 3f2a9c1e5b7d4f6a8c0e2b4d6f8a0c2e4b6d8f0a, session 1b0e1c62-7d3e-4f55-9a41-6c0f2b9e8d11, "
                "run pnpm test, see src/components/Button.tsx, sk-learn is a library")
        self.assertEqual(S.find(text), [])

    def test_redact_hides_values_and_emails(self):
        text = f"key {FAKE['anthropic-key']} from pat.doe@example.com"
        out, n = S.redact_text(text)
        self.assertEqual(n, 2)
        self.assertNotIn(FAKE["anthropic-key"], out)
        self.assertNotIn("example.com", out)
        self.assertIn("[REDACTED]", out)
        self.assertIn("[EMAIL]", out)

    def test_scan_counts_locations_never_values(self):
        with tempfile.TemporaryDirectory() as d:
            proj = os.path.join(d, "projects", "p")
            os.makedirs(proj)
            line = {"type": "user", "message": {"content": f"why 401?\\n{FAKE['anthropic-key']} pat@example.com"},
                    "signature": FAKE["high-entropy"] * 3}
            with open(os.path.join(proj, "s.jsonl"), "w", encoding="utf-8") as fh:
                fh.write(json.dumps({"type": "system"}) + "\n" + json.dumps(line) + "\n")
            hist = os.path.join(d, "history.jsonl")
            with open(hist, "w", encoding="utf-8") as fh:
                fh.write(json.dumps({"display": FAKE["github-token"]}) + "\n")
            claude_md = os.path.join(d, "CLAUDE.md")
            with open(claude_md, "w", encoding="utf-8") as fh:
                fh.write("- Use pnpm.\n")
            out = os.path.join(d, "scan.json")
            with contextlib.redirect_stdout(io.StringIO()):
                S.main(["scan", "--out", out, "--transcripts", os.path.join(d, "projects"),
                        "--history", hist, claude_md])
            raw = open(out, encoding="utf-8").read()
            res = json.loads(raw)
            self.assertEqual(res["findings"], {"anthropic-key": 1, "github-token": 1})
            self.assertEqual(res["personal_data"], {"email": 1})
            self.assertEqual(res["sources"], {"transcripts": 1, "history": 1, "instruction-files": 1})
            self.assertEqual(sorted(res["rotate"]), ["anthropic-key", "github-token"])
            self.assertEqual({(x["kind"], x["line"]) for x in res["locations"]},
                             {("anthropic-key", 2), ("github-token", 1)})
            for value in FAKE.values():
                self.assertNotIn(value, raw)
            self.assertNotIn("example.com", raw)
            self.assertEqual([(x["kind"], x["line"]) for x in res["personal_locations"]], [("email", 2)])  # N8
            self.assertFalse(res["instruction_files_read"])

    def test_missing_instruction_files_list_is_empty_with_a_warning(self):
        """N1: the first scan runs before 0.2 writes instruction-files.json; it must not exit 2."""
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "scan.json")
            listing = os.path.join(d, "instruction-files.json")
            err = io.StringIO()
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                self.assertEqual(S.main(["scan", "--out", out, "--instruction-files", listing]), 0)
            self.assertIn("does not exist yet", err.getvalue())
            self.assertFalse(json.load(open(out, encoding="utf-8"))["instruction_files_read"])
            with open(listing, "w", encoding="utf-8") as fh:
                json.dump({"files": []}, fh)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(S.main(["scan", "--out", out, "--instruction-files", listing]), 0)
            self.assertTrue(json.load(open(out, encoding="utf-8"))["instruction_files_read"])
            with open(listing, "w", encoding="utf-8") as fh:
                fh.write("{broken")
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(S.main(["scan", "--out", out, "--instruction-files", listing]), 2)

    def test_redact_cli(self):
        sys.stdin = io.StringIO(f"token {FAKE['slack-token']}\n")
        out, err = io.StringIO(), io.StringIO()
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                self.assertEqual(S.main(["redact"]), 0)
        finally:
            sys.stdin = sys.__stdin__
        self.assertEqual(out.getvalue(), "token [REDACTED]\n")
        self.assertIn("1 replacements", err.getvalue())


if __name__ == "__main__":
    unittest.main()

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

    def scan(self, d, *extra):
        out = os.path.join(d, "scan.json")
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            code = S.main(["scan", "--out", out, "--transcripts", os.path.join(d, "p"), *extra])
        if code:
            return code, None
        with open(out, encoding="utf-8") as fh:
            return code, json.load(fh)

    def corpus(self, d, files=4, lines=30):
        os.makedirs(os.path.join(d, "p"))
        for i in range(files):
            with open(os.path.join(d, "p", f"s{i}.jsonl"), "w", encoding="utf-8") as fh:
                for n in range(1, lines + 1):
                    text = FAKE["github-token"] if n == lines - i else f"line {n} é"
                    fh.write(json.dumps({"message": {"content": text}}, ensure_ascii=False) + "\n")

    def test_workers_and_shards_give_the_single_process_result(self):
        old = S.SHARD_BYTES
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            self.corpus(a)
            self.corpus(b)
            _, parallel = self.scan(a, "--jobs", "3")
            try:
                S.SHARD_BYTES = 97     # shards that start and end inside lines
                _, sharded = self.scan(b, "--jobs", "1")
            finally:
                S.SHARD_BYTES = old
        for res, d in ((parallel, a), (sharded, b)):
            self.assertEqual(res["findings"], {"github-token": 4})
            self.assertEqual({(os.path.relpath(x["path"], d), x["line"]) for x in res["locations"]},
                             {(os.path.join("p", f"s{i}.jsonl"), 30 - i) for i in range(4)})

    def test_interrupted_scan_resumes_and_rescans_only_changed_files(self):
        scanned = []
        real = S.scan_shard
        with tempfile.TemporaryDirectory() as d:
            self.corpus(d)
            S.scan_shard = lambda job: scanned.append(job[0]) or real(job)
            try:
                code, _ = self.scan(d, "--jobs", "1", "--max-seconds", "0")
                self.assertEqual((code, len(scanned)), (3, 1))
                self.assertFalse(os.path.exists(os.path.join(d, "scan.json")))
                cache = os.path.join(d, "scan.json.cache.jsonl")
                with open(cache, "a", encoding="utf-8") as fh:
                    fh.write('{"v": "cut o')      # a write the interruption cut off
                code, res = self.scan(d, "--jobs", "1")
                self.assertEqual((code, len(scanned)), (0, 4))
                self.assertEqual(res["findings"], {"github-token": 4})
                with open(os.path.join(d, "p", "s0.jsonl"), "a", encoding="utf-8") as fh:
                    fh.write(json.dumps({"message": {"content": FAKE["github-token"]}}) + "\n")
                _, res = self.scan(d, "--jobs", "1")
                self.assertEqual((len(scanned), res["findings"]), (5, {"github-token": 5}))
                self.assertEqual(os.stat(cache).st_mode & 0o777, 0o600)
                with open(cache, encoding="utf-8") as fh:
                    self.assertNotIn(FAKE["github-token"], fh.read())
            finally:
                S.scan_shard = real

    def test_high_entropy_is_aggregated_and_ignores_blobs_and_slugs(self):
        blob = "/".join([FAKE["high-entropy"]] * 200)
        slug = "feat/TASKS-23971_Translations-tab-For-The-New-Editor-V2"
        self.assertEqual(S.find(blob + " " + slug, wide=False), [])
        self.assertTrue(S.find(blob))      # redaction keeps the wide rule
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "p"))
            with open(os.path.join(d, "p", "s.jsonl"), "w", encoding="utf-8") as fh:
                for _ in range(500):
                    fh.write(json.dumps({"message": {"content": FAKE["high-entropy"]}, "gitBranch": slug}) + "\n")
            _, res = self.scan(d, "--jobs", "1")
        self.assertEqual(res["findings"], {"high-entropy": 500})
        self.assertEqual(res["locations"], [])
        self.assertEqual([(x["count"], x["first_line"]) for x in res["high_entropy_files"]], [(500, 1)])
        self.assertEqual((res["rotate"], res["check"]), ([], ["high-entropy"]))

    def test_output_is_capped_but_counts_are_complete_and_rare_kinds_come_first(self):
        old = S.MAX_ROWS
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "p"))
            with open(os.path.join(d, "p", "s.jsonl"), "w", encoding="utf-8") as fh:
                for _ in range(S.MAX_LINES + 10):
                    fh.write(json.dumps({"c": FAKE["env-secret"]}) + "\n")
                fh.write(json.dumps({"c": FAKE["slack-token"]}) + "\n")
            try:
                S.MAX_ROWS = 5
                _, res = self.scan(d, "--jobs", "1")
            finally:
                S.MAX_ROWS = old
        self.assertEqual(res["findings"], {"env-secret": S.MAX_LINES + 10, "slack-token": 1})
        self.assertEqual((len(res["locations"]), res["omitted"]["locations"]), (5, S.MAX_LINES + 1 - 5))
        self.assertEqual(res["locations"][0]["kind"], "slack-token")

    def test_needles_never_hide_a_pattern(self):
        for kind, value in FAKE.items():
            if kind in S.NEEDLES:
                self.assertTrue(any(n in value for n in S.NEEDLES[kind]), kind)
        self.assertEqual([k for k, _a, _b in S.find("AWS_x_Secret = " + "aB3/" * 10)][:1], ["aws-secret-key"])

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

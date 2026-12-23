import contextlib
import io
import json
import os
import re
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import scrub_summary as S  # noqa: E402

TEMPLATE_PATH = os.path.join(HERE, "..", "..", "templates", "report.md")
with open(TEMPLATE_PATH, encoding="utf-8") as fh:
    TEMPLATE = fh.read()

FILL = {"<os>": "macos", "<model>": "claude-sonnet-5-6", "<effort>": "high", "<share>": "0.12",
        "<stack>": "python-uv", "<rate>": "0.82", "<low>": "0.71", "<high>": "0.90",
        "<design, review or fix>": "review", "<current, contract or tier>": "contract",
        "<ADOPT, TRADEOFF, NO_GAIN, REJECT or INCONCLUSIVE>": "ADOPT",
        "<pass or fail>": "pass", "<pass, fail or not run>": "pass", "<n>": "3",
        "<full, partial or triage only>": "full", "<P0 to P11, or PF>": "P11"}
FILL[next(k for k in re.findall(r"<[^>]*>", TEMPLATE) if k.startswith("<completed"))] = "completed"


def filled_report(extra_inside: str = "", extra_outside: str = "") -> str:
    text = TEMPLATE
    for k, v in FILL.items():
        start, end = text.index(S.START), text.index(S.END)
        text = text[:start] + text[start:end].replace(k, v) + text[end:]
    end = text.index(S.END)
    return text[:end] + extra_inside + text[end:] + extra_outside


class Scrub(unittest.TestCase):
    def kinds(self, result):
        return {f["kind"] for f in result["findings"]}

    def test_clean_filled_summary_passes(self):
        r = S.scrub(filled_report(), TEMPLATE)
        self.assertTrue(r["pass"], r["findings"])
        self.assertGreater(r["checked_lines"], 40)

    def test_only_the_section_is_checked(self):
        r = S.scrub(filled_report(extra_outside="\nRepo /Users/x/secret-repo, `sk:acme:review`\n"), TEMPLATE)
        self.assertTrue(r["pass"], r["findings"])

    def test_unfilled_placeholder_fails(self):
        self.assertIn("unfilled", self.kinds(S.scrub(TEMPLATE, TEMPLATE)))

    def test_missing_markers_fail(self):
        r = S.scrub("# report\nno markers\n", TEMPLATE)
        self.assertFalse(r["pass"])
        self.assertEqual(self.kinds(r), {"markers"})

    def test_path_and_file_fail(self):
        k = self.kinds(S.scrub(filled_report("| Note | see ~/work/app/src/index.ts |\n"), TEMPLATE))
        self.assertIn("path", k)
        self.assertIn("file", k)

    def test_url_email_code_fail(self):
        k = self.kinds(S.scrub(filled_report(
            "| Note | https://example.com |\n| Owner | someone@example.com |\n| Cmd | `make test` |\n"), TEMPLATE))
        self.assertTrue({"url", "email", "code"} <= k, k)

    def test_secret_is_found_and_not_echoed(self):
        key = "sk-ant-" + "a1B2c3D4e5F6g7H8i9J0k1L2"
        r = S.scrub(filled_report(f"| Key | {key} |\n"), TEMPLATE)
        self.assertIn("secret", self.kinds(r))
        self.assertNotIn(key, json.dumps(r))

    def test_item_id_fails(self):
        self.assertIn("item_id", self.kinds(S.scrub(filled_report("| Item | sk:acme:review |\n"), TEMPLATE)))

    def test_banned_names_from_config_and_items(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = os.path.join(d, "audit-config.yaml")
            with open(cfg, "w", encoding="utf-8") as fh:
                fh.write("repos:\n  r1:\n    path: \"/abs/orbit-payments\"\n"
                         "plugin_sources:\n  s1:\n    path: \"/abs/team-plugins\"\n"
                         "    marketplace: acme-market\n    plugins: [acme]\n")
            items = os.path.join(d, "items.jsonl")
            with open(items, "w", encoding="utf-8") as fh:
                fh.write(json.dumps({"id": "sk:acme:ledger-check", "source": "plugin:acme@acme-market"}) + "\n")
            banned = S.config_names(cfg) | S.item_names(items)
        self.assertTrue({"orbit-payments", "team-plugins", "acme-market", "acme", "ledger-check"} <= banned)
        r = S.scrub(filled_report("| Repo | orbit-payments |\n| Skill | ledger-check |\n"), TEMPLATE, banned)
        names = {f["text"] for f in r["findings"] if f["kind"] == "name"}
        self.assertEqual(names, {"orbit-payments", "ledger-check"})

    def test_banned_name_that_is_a_template_word_is_not_flagged(self):
        r = S.scrub(filled_report(), TEMPLATE, banned={"review"})
        self.assertTrue(r["pass"], r["findings"])

    def test_unknown_word_fails(self):
        r = S.scrub(filled_report("| Hooks | 3 plus the payroll exporter |\n"), TEMPLATE)
        bad = {f["text"] for f in r["findings"] if f["kind"] == "vocabulary"}
        self.assertTrue({"plus", "payroll", "exporter"} <= bad, bad)

    def test_prompt_text_fails(self):
        prompt = "please fix the flaky retry test in the billing worker before friday"
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "t-0001"))
            with open(os.path.join(d, "t-0001", "task.yaml"), "w", encoding="utf-8") as fh:
                fh.write(f"id: t-0001\nprompt: |\n  {prompt}\n")
            sh = S.task_shingles([d])
        r = S.scrub(filled_report(f"| Example | {prompt} |\n"), TEMPLATE, prompt_shingles=sh)
        self.assertIn("prompt_text", self.kinds(r))

    def test_run_status_rows_required(self):
        """A stopped or reduced run must say so: the three run-status rows and their values are required."""
        stopped = filled_report().replace("| Run mode | full |", "| Run mode | triage only |") \
            .replace("| Phase reached | P11 |", "| Phase reached | P3 |") \
            .replace("| Stopped because | completed |", "| Stopped because | setup too small |")
        self.assertTrue(S.scrub(stopped, TEMPLATE)["pass"], S.scrub(stopped, TEMPLATE)["findings"])
        gone = filled_report().replace("| Stopped because | completed |\n", "")
        r = S.scrub(gone, TEMPLATE)
        self.assertIn("missing_row", self.kinds(r))
        odd = filled_report().replace("| Phase reached | P11 |", "| Phase reached | done |")
        self.assertIn("bad_value", self.kinds(S.scrub(odd, TEMPLATE)))

    def test_run_status_rows_must_agree(self):
        """N6: the rows agree with each other and with state.json; N9: the stop-reason rule."""
        def stopped(mode, phase, reason):
            return filled_report().replace("| Run mode | full |", f"| Run mode | {mode} |") \
                .replace("| Phase reached | P11 |", f"| Phase reached | {phase} |") \
                .replace("| Stopped because | completed |", f"| Stopped because | {reason} |")
        self.assertIn("status_mismatch", self.kinds(S.scrub(stopped("triage only", "P3", "completed"), TEMPLATE)))
        self.assertIn("status_mismatch", self.kinds(S.scrub(stopped("triage only", "P11", "setup too small"),
                                                            TEMPLATE)))
        state = {"mode": {"name": "triage-only", "verdict": "not-worthwhile"},
                 "stop": {"phase_reached": "P1", "reason": "setup too small"}}
        ok = stopped("triage only", "P1", "setup too small")
        self.assertTrue(S.scrub(ok, TEMPLATE, state=state)["pass"], S.scrub(ok, TEMPLATE, state=state)["findings"])
        self.assertIn("state_mismatch", self.kinds(S.scrub(stopped("full", "P1", "setup too small"), TEMPLATE,
                                                           state=state)))
        self.assertIn("state_mismatch", self.kinds(S.scrub(stopped("triage only", "P3", "setup too small"),
                                                           TEMPLATE, state=state)))
        wrong = dict(state, stop={"phase_reached": "P1", "reason": "triage only chosen"})
        self.assertIn("stop_reason_rule", self.kinds(S.scrub(stopped("triage only", "P1", "triage only chosen"),
                                                             TEMPLATE, state=wrong)))
        done = {"mode": {"name": "full", "verdict": "full-possible"}, "stop": {"phase_reached": None, "reason": None}}
        self.assertTrue(S.scrub(filled_report(), TEMPLATE, state=done)["pass"])

    def test_snapshot_folder_name_is_banned(self):
        """N5: a snapshot repo's path ends in its ID; the person's own folder name is in snapshot_of."""
        with tempfile.TemporaryDirectory() as d:
            cfg = os.path.join(d, "audit-config.yaml")
            with open(cfg, "w", encoding="utf-8") as fh:
                fh.write('repos:\n  r1:\n    path: "/lab/snapshots/r1"\n    snapshot_of: "/home/me/code/design"\n')
            self.assertIn("design", S.config_names(cfg))

    def test_missing_tasks_dir_is_skipped_before_p5_with_state(self):
        """N4: a run stopped before P5 has no tasks directory; with --state that is not an error."""
        with tempfile.TemporaryDirectory() as d:
            report = os.path.join(d, "r.md")
            with open(report, "w", encoding="utf-8") as fh:
                fh.write(filled_report().replace("| Run mode | full |", "| Run mode | triage only |")
                         .replace("| Phase reached | P11 |", "| Phase reached | P1 |")
                         .replace("| Stopped because | completed |", "| Stopped because | setup too small |"))
            state = os.path.join(d, "state.json")
            with open(state, "w", encoding="utf-8") as fh:
                json.dump({"mode": {"name": "triage-only", "verdict": "not-worthwhile"},
                           "stop": {"phase_reached": "P1", "reason": "setup too small"}}, fh)
            args = ["--report", report, "--template", TEMPLATE_PATH, "--tasks", os.path.join(d, "tasks")]
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(S.main(args + ["--state", state]), 0)
                self.assertEqual(S.main(args), 2)

    def test_missing_tasks_dir_is_a_usage_error(self):
        with tempfile.TemporaryDirectory() as d:
            good = os.path.join(d, "good.md")
            with open(good, "w", encoding="utf-8") as fh:
                fh.write(filled_report())
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(S.main(["--report", good, "--template", TEMPLATE_PATH,
                                         "--tasks", os.path.join(d, "no-such-dir")]), 2)

    def test_template_section_has_no_sensitive_slots(self):
        start, end = TEMPLATE.index(S.START), TEMPLATE.index(S.END)
        sec = TEMPLATE[start:end]
        for slot in re.findall(r"<[^>]*>", sec):
            self.assertNotRegex(slot.lower(), r"name|path|prompt|repo|item|text|note",
                                f"template slot {slot} invites sensitive text")

    def test_cli_exit_codes(self):
        with tempfile.TemporaryDirectory() as d:
            good, bad, out = (os.path.join(d, n) for n in ("good.md", "bad.md", "out.json"))
            with open(good, "w", encoding="utf-8") as fh:
                fh.write(filled_report())
            with open(bad, "w", encoding="utf-8") as fh:
                fh.write(filled_report("| Note | /etc/hosts |\n"))
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(S.main(["--report", good, "--template", TEMPLATE_PATH, "--out", out]), 0)
                self.assertEqual(S.main(["--report", bad, "--template", TEMPLATE_PATH]), 1)
                self.assertEqual(S.main(["--report", os.path.join(d, "missing.md"), "--template", TEMPLATE_PATH]), 2)
            with open(out, encoding="utf-8") as fh:
                self.assertTrue(json.load(fh)["pass"])


if __name__ == "__main__":
    unittest.main()

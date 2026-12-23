"""Gate checks and feasibility rules added after the teammate 3b and 2c re-tests."""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import contradiction_pairs as C  # noqa: E402
import feasibility as F  # noqa: E402
import gatecheck as G  # noqa: E402
from test_gatecheck import Fixture, failing, load, sha, write  # noqa: E402

PROJECT_ROW = "Every repo in scope scanned for project files; none missing"
REPO_ROW = "Every repo exists, is a git work tree, and has stack, restore and checks (or the person's words)"
CEILING_ROW = "Ceiling recorded"
DL_ROW = "Downloads answered"
FLOW_ROW = "Every flow type has a row (found or not); flows in scope approved"
COUNT_ROW = "Item counts match an independent count"
FEAS_ROW = "Feasibility verdict computed and shown; the person's mode recorded"
PREREG = F.analyze.load_yaml(os.path.join(os.path.dirname(os.path.dirname(HERE)), "templates", "preregistration.yaml"))


def facts(**kw):
    f = {"skills_agents_testable": 10, "prose_always_on_tokens": 900, "prose_groups_estimated": 8,
         "always_on_tokens": 1200, "window_days": 30, "typed_sessions": 60, "repos_in_scope": 2, "git_repos": 2,
         "real_task_candidates": 60, "usage_events": 40, "flows_in_scope": 0, "ceiling_usd": 10 ** 6}
    f.update(kw)
    return f


class G0Retest(unittest.TestCase):
    def setUp(self):
        self.f = Fixture()

    def tearDown(self):
        self.f.close()

    def cfg(self, old, new):
        self.f.set_config(self.f.config_text.replace(old, new))

    def test_snapshot_parents_come_from_the_persons_folder(self):
        """N2: parents of a snapshot are its snapshot_of folder's; never LAB or the user's CFG/CLAUDE.md."""
        home = self.f.home
        mine = os.path.join(home, "code", "todo-ts")
        write(os.path.join(home, "code", "CLAUDE.md"), "# code\n")
        self.cfg('    stack: python-uv\n', f'    snapshot_of: "{mine}"\n    stack: python-uv\n')
        res = G.run_gate(self.f.run, "G0")
        row = next(c for c in res["checks"] if c["check"] == PROJECT_ROW)
        self.assertTrue(any("code/CLAUDE.md" in p for p in row["value"]["problems"]), row["value"])
        cfg = os.path.join(home, ".claude")
        snap = os.path.join(cfg, "setup-lab", "snapshots", "r1")
        os.makedirs(snap, exist_ok=True)
        write(os.path.join(cfg, "CLAUDE.md"), "# user\n")
        write(os.path.join(cfg, "setup-lab", "CLAUDE.md"), "# lab\n")
        got = G.parent_instruction_files(snap, home, (os.path.join(cfg, "setup-lab"), os.path.join(cfg, "CLAUDE.md")))
        self.assertEqual(got, set())
        self.assertEqual(len(G.parent_instruction_files(snap, home)), 2)

    def test_zero_repos_pass_only_with_triage_only(self):
        """N12: a person with no git repo still reaches triage-only."""
        text = self.f.config_text
        start, end = text.index("repos:\n"), text.index("budget:")
        self.f.set_config(text[:start] + "repos: {}\n" + text[end:])
        self.f.state["mode"] = {"name": None, "items": [], "flows": [], "verdict": None}
        self.f.save_state()
        self.assertIn(REPO_ROW, failing(G.run_gate(self.f.run, "G0")))
        self.f.state["mode"]["name"] = "triage-only"
        self.f.save_state()
        self.assertNotIn(REPO_ROW, failing(G.run_gate(self.f.run, "G0")))

    def test_zero_ceiling_and_deferred_answers(self):
        """N3, N10: $0 is a valid ceiling; downloads and 0.8 may wait for the mode."""
        self.cfg("ceiling_usd: 200", "ceiling_usd: 0")
        self.assertNotIn(CEILING_ROW, failing(G.run_gate(self.f.run, "G0")))
        self.cfg("ceiling_usd: 0", "ceiling_usd: -1")
        self.assertIn(CEILING_ROW, failing(G.run_gate(self.f.run, "G0")))
        self.cfg("ceiling_usd: -1", "ceiling_usd: 0")
        self.cfg("dependencies: false", "dependencies: deferred")
        self.cfg('    stack: python-uv\n', '    setup: deferred\n')
        bad = failing(G.run_gate(self.f.run, "G0"))
        self.assertNotIn(DL_ROW, bad)
        self.assertNotIn(REPO_ROW, bad)
        self.cfg("dependencies: deferred", "dependencies: later")
        self.assertIn(DL_ROW, failing(G.run_gate(self.f.run, "G0")))

    def test_restore_placeholder_only_hash(self):
        """NEW-14: <hash> is filled by the harness; any other placeholder is prose, not a command."""
        self.cfg('restore: "uv sync --frozen --offline"', 'restore: "cp -cR $CACHE/deps/<hash>/. ."')
        self.assertNotIn(REPO_ROW, failing(G.run_gate(self.f.run, "G0")))
        self.cfg('<hash>/. ."', '<lockfile>/. ."')
        self.assertIn(REPO_ROW, failing(G.run_gate(self.f.run, "G0")))

    def test_flow_in_scope_flags_agree_with_config(self):
        """NEW-12: flows.json in_scope is true exactly for config.flows.fidelity."""
        flows = load(self.f.p("preflight", "flows.json"))
        flows[0]["in_scope"] = False
        write(self.f.p("preflight", "flows.json"), json.dumps(flows))
        self.assertIn(FLOW_ROW, failing(G.run_gate(self.f.run, "G0")))

    def test_secret_scan_must_be_rerun_after_02(self):
        """N1: the first scan may run before instruction-files.json exists; G0 needs the re-run."""
        scan = load(self.f.p("preflight", "secret-scan.json"))
        scan["instruction_files_read"] = False
        write(self.f.p("preflight", "secret-scan.json"), json.dumps(scan))
        self.assertTrue(any(c.startswith("Secret scan") for c in failing(G.run_gate(self.f.run, "G0"))))


class G1Retest(unittest.TestCase):
    def setUp(self):
        self.f = Fixture()
        self.f.fill_always_on()

    def tearDown(self):
        self.f.close()

    def test_counts_are_recomputed_not_read_from_reconcile(self):
        """N14: a last line 'unexplained: 0' no longer passes when the disk disagrees."""
        cfg = os.path.join(self.f.home, ".claude")
        write(os.path.join(cfg, "skills", "tidy", "SKILL.md"), "---\nname: tidy\n---\n")
        self.assertIn(COUNT_ROW, failing(G.run_gate(self.f.run, "G1")))
        self.f.save_items(self.f.items() + [{"id": "sk:user:tidy", "kind": "skill", "source": "user",
                                             "path": os.path.join(cfg, "skills", "tidy", "SKILL.md"), "sha256": "h",
                                             "always_on_tokens": 2, "on_invoke_tokens": 2}])
        self.f.refresh_feasibility()
        self.assertNotIn(COUNT_ROW, failing(G.run_gate(self.f.run, "G1")))
        install = os.path.join(cfg, "plugins", "cache", "m", "kit", "1.0.0")
        write(os.path.join(install, "agents", "fixer.md"), "---\nname: fixer\n---\n")
        write(os.path.join(cfg, "settings.json"), json.dumps({"enabledPlugins": {"kit@m": True}}))
        write(os.path.join(cfg, "plugins", "installed_plugins.json"), json.dumps(
            {"version": 2, "plugins": {"kit@m": [{"installPath": install, "version": "1.0.0"}]}}))
        row = next(c for c in G.run_gate(self.f.run, "G1")["checks"] if c["check"] == COUNT_ROW)
        self.assertEqual(row["value"]["differences"], ["kit agents: 1 on disk, 0 items"])

    def test_full_mode_needs_deferred_answers_and_a_ceiling(self):
        """N3/N10: what G0 let wait must be answered once the mode needs it."""
        self.f.set_config(self.f.config_text.replace("ceiling_usd: 200", "ceiling_usd: 0")
                          .replace("dependencies: false", "dependencies: deferred"))
        self.f.state["mode"]["name"] = "full"
        self.f.save_state()
        self.f.refresh_feasibility()
        row = next(c for c in G.run_gate(self.f.run, "G1")["checks"] if c["check"] == FEAS_ROW)
        probs = " ".join(row["value"]["problems"])
        self.assertIn("downloads.dependencies still deferred", probs)
        self.assertIn("needs a ceiling above 0", probs)


class G2Contradictions(unittest.TestCase):
    def setUp(self):
        self.f = Fixture()
        f = self.f
        write(f.p("triage", "units.jsonl"), "")
        f.state["approvals"].append({"topic": "classification", "words": "Table looks right.", "at": "x"})
        f.state["approvals"].append({"topic": "deny-untested", "words": "Fine, untested.", "at": "x"})
        f.state["gates"]["G2"]["approval"] = "Apply all hygiene. Contradiction: keep the exact rule."
        write(f.p("triage", "classification-a.jsonl"), "")
        write(f.p("triage", "groups.json"), "[]")
        write(f.p("triage", "summary.md"), "no merges\n")
        write(f.p("triage", "hygiene.md"), "none\n")
        write(f.p("triage", "hygiene-applied.md"), "none\n")
        write(f.p("baseline.json"), "{}")
        f.state["baseline_hash"] = sha(f.p("baseline.json"))
        f.save_state()
        self.extra = [{"id": "u:sk:proj-r1:review-pr#001", "text": "Treat the design spec as a guideline."},
                      {"id": "u:mem-r1-design#001", "text": "Implement designs exactly, pixel for pixel."}]
        write(f.p("triage", "contradiction-extra.jsonl"), "".join(json.dumps(x) + "\n" for x in self.extra))
        self.cands = C.candidates(self.extra, load(f.p("preflight", "flows.json")))
        write(f.p("triage", "contradiction-candidates.jsonl"), "".join(json.dumps(x) + "\n" for x in self.cands))

    def tearDown(self):
        self.f.close()

    def contra(self):
        res = G.run_gate(self.f.run, "G2")
        return next(c for c in res["checks"] if c["check"].startswith("Contradictions")), res

    def test_every_spec_candidate_needs_a_fidelity_decision(self):
        self.assertEqual(len(self.cands), 1)
        self.assertTrue(self.cands[0]["fidelity_relevant"])
        self.assertEqual(self.cands[0]["flows"], ["sk:proj-r1:review-pr"])
        row, _ = self.contra()
        self.assertFalse(row["pass"])
        a, b = self.cands[0]["a"], self.cands[0]["b"]
        write(self.f.p("triage", "contradiction-review.jsonl"), json.dumps({"a": a, "b": b, "conflict": True}) + "\n")
        row, _ = self.contra()
        self.assertTrue(any("fidelity_candidate decision" in p for p in row["value"]["problems"]))
        write(self.f.p("triage", "contradiction-review.jsonl"),
              json.dumps({"a": a, "b": b, "conflict": True, "fidelity_candidate": True}) + "\n")
        c = {"a": a, "b": b, "subject": "spec fidelity", "kind": "spec-vs-default", "conflict": "x",
             "fidelity_candidate": False, "flow_types": [], "decision": "Keep exact."}
        write(self.f.p("triage", "contradictions.jsonl"), json.dumps(c) + "\n")
        row, _ = self.contra()
        self.assertTrue(any("PF candidate" in p for p in row["value"]["problems"]))
        c.update(fidelity_candidate=True, flow_types=["review"])
        write(self.f.p("triage", "contradictions.jsonl"), json.dumps(c) + "\n")
        row, res = self.contra()
        self.assertTrue(row["pass"], row["value"])
        self.assertEqual(failing(res), [])

    def test_stale_candidates_fail(self):
        write(self.f.p("triage", "contradiction-candidates.jsonl"), "")
        row, _ = self.contra()
        self.assertTrue(any("fresh contradiction_pairs.py run" in p for p in row["value"]["problems"]))


class FeasibilityRetest(unittest.TestCase):
    def test_recommendation_never_exceeds_the_ceiling(self):
        """NEW-2: over the ceiling, partial only if its smallest form fits; else triage-only with the cost."""
        res = F.verdict(facts(ceiling_usd=300), PREREG)
        self.assertEqual(res["verdict"], "full-over-ceiling")
        smallest = res["modes"]["partial"]["cost_usd_smallest"][0]
        self.assertGreater(smallest, 300)
        self.assertEqual(res["recommended_mode"], "triage-only")
        self.assertTrue(any(str(smallest) in r for r in res["reasons"]))
        res = F.verdict(facts(ceiling_usd=smallest), PREREG)
        self.assertEqual(res["recommended_mode"], "partial")
        res = F.verdict(facts(ceiling_usd=0), PREREG)
        self.assertEqual(res["recommended_mode"], "triage-only")
        for ceiling in (0, 300, 2000, 10 ** 6):
            r = F.verdict(facts(ceiling_usd=ceiling, flows_in_scope=1), PREREG)
            cost = {"triage-only": 0, "partial": r["smallest_ceiling_usd"]["partial"],
                    "full": r["smallest_ceiling_usd"]["full"]}[r["recommended_mode"]]
            self.assertLessEqual(cost, ceiling, (ceiling, r["recommended_mode"]))

    def test_prose_groups_follow_the_grouping_rule(self):
        """NEW-3: groups = max(topics, size groups), not tokens alone; both sides tested."""
        many_topics = "\n".join(f"## Topic {i}\n\n- rule a{i}\n- rule b{i}\n" for i in range(9))
        self.assertEqual(F.prose_shape(many_topics), (18, 9))
        flat = "# Rules\n\n" + "\n".join(f"- short rule {i}" for i in range(40))
        self.assertEqual(F.prose_shape(flat), (40, 1))
        steps = "## Release\n\n1. one\n2. two\n3. three\n\n| a | b |\n|---|---|\n| x | y |\n| z | w |\n"
        self.assertEqual(F.prose_shape(steps), (3, 1))
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            p1, p2 = os.path.join(d, "a.md"), os.path.join(d, "b.md")
            write(p1, many_topics)
            write(p2, flat)
            self.assertEqual(F.prose_groups([(p1, 200)])["groups"], 9)           # topic-bound
            self.assertEqual(F.prose_groups([(p2, 4000)])["groups"], 5)          # size-bound: 40 units, 8 per group
            self.assertEqual(F.prose_groups([(p2, 200)])["groups"], 1)           # 600 tokens hold all 40
            self.assertEqual(F.prose_groups([(None, 1200)])["groups"], 2)        # unreadable: 25 tokens a unit, 600 a group

    def test_few_factors_skip_the_screen(self):
        """M4 residue: with fewer than min_factors, full confirms each factor and runs no factorial."""
        est = F.estimate(PREREG, 1, 0, 0)
        self.assertEqual(est["full"]["by_phase"]["P8"], 0)
        self.assertGreater(F.estimate(PREREG, 4, 0, 0)["full"]["by_phase"]["P8"], 0)


if __name__ == "__main__":
    unittest.main()

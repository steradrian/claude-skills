"""Gate checks added after the third dry run (near-empty setup) and the second re-test."""
import json
import os
import shutil
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import feasibility as F  # noqa: E402
import gatecheck as G  # noqa: E402
from test_gatecheck import Fixture, failing, load, write  # noqa: E402

REPO_ROW = "Every repo exists, is a git work tree, and has stack, restore and checks (or the person's words)"
SPOT_ROW = "Usage computed; min(3, invocations found) spot-checks confirmed, or no usage to check"
FEAS_ROW = "Feasibility verdict computed and shown; the person's mode recorded"
ITEM_ROW = "Every project file, instruction file, hook, permission and server has an item; docs and memory backed up"


def extra_repo(rid, path, restore="cp -cR x .", extra=""):
    return (f'  {rid}:\n    path: "{path}"\n    stack: other\n    restore: {restore}\n'
            f'    no_checks: "none yet"\n{extra}')


class SmallSetups(unittest.TestCase):
    def setUp(self):
        self.f = Fixture()

    def tearDown(self):
        self.f.close()

    def add_repos(self, text):
        self.f.set_config(self.f.config_text.replace("budget:", text + "budget:"))

    def test_g1_zero_usage_needs_no_spotcheck_and_no_made_up_one(self):
        """B2: with 0 invocations the spot-check says so; a 'confirmed' line would be made up."""
        self.f.fill_always_on()
        write(self.f.p("inventory", "usage-events.jsonl"), "")
        self.f.refresh_feasibility()
        self.assertIn(SPOT_ROW, failing(G.run_gate(self.f.run, "G1")))
        write(self.f.p("inventory", "usage-spotcheck.md"), "no usage to check (0 invocations)\n")
        self.assertEqual(failing(G.run_gate(self.f.run, "G1")), [])
        write(self.f.p("inventory", "usage-events.jsonl"), json.dumps({"kind": "skill", "name": "x"}) + "\n")
        self.f.refresh_feasibility()
        self.assertIn(SPOT_ROW, failing(G.run_gate(self.f.run, "G1")))
        write(self.f.p("inventory", "usage-spotcheck.md"), "- event 1 confirmed\n")
        self.assertEqual(failing(G.run_gate(self.f.run, "G1")), [])

    def test_g0_repo_must_exist_and_be_a_git_work_tree(self):
        """M1, minor 4: a missing path and a non-git folder fail G0 with a clear message."""
        plain = os.path.join(self.f.root, "code", "todo-ts")
        os.makedirs(plain)
        gone = os.path.join(self.f.root, "code", "old-api")
        self.add_repos(extra_repo("r2", plain) + extra_repo("r3", gone))
        self.f.pf.update({rid: {k: [] for k in G.PROJECT_KINDS} for rid in ("r2", "r3")})
        write(self.f.p("preflight", "project-files.json"), json.dumps(self.f.pf))
        row = next(c for c in G.run_gate(self.f.run, "G0")["checks"] if c["check"] == REPO_ROW)
        self.assertFalse(row["pass"])
        probs = " ".join(row["value"]["problems"])
        self.assertIn("r2: not a git work tree", probs)
        self.assertIn("r3: path does not exist", probs)

    def test_g0_restore_none_needs_the_persons_words(self):
        """N8: a repo with nothing to restore says `restore: none` and why."""
        self.f.set_config(self.f.config_text.replace('restore: "uv sync --frozen --offline"', "restore: none"))
        self.assertEqual(failing(G.run_gate(self.f.run, "G0")), [REPO_ROW])
        self.f.set_config(self.f.config_text.replace(
            "restore: none", 'restore: none\n    no_restore: "tools come from the system"'))
        self.assertEqual(failing(G.run_gate(self.f.run, "G0")), [])

    def test_g0_other_tool_file_on_disk_needs_an_entry(self):
        """N12: an AGENTS.md at ~ with `shared_files: {}` fails G0 until the person is asked."""
        agents = os.path.join(self.f.home, "AGENTS.md")
        write(agents, "copy of CLAUDE.md\n")
        name = "Every instruction file another tool may read has the person's answer"
        self.assertEqual(failing(G.run_gate(self.f.run, "G0")), [name])
        entry = (f'  shared_files:\n    f1:\n      path: "{agents}"\n      read_by: codex\n'
                 f'      relation: copy\n      loaded_by_claude: false')
        self.f.set_config(self.f.config_text.replace("  shared_files: {}", entry))
        self.f.backup(extra=[agents])
        self.assertEqual(failing(G.run_gate(self.f.run, "G0")), [])

    def test_g0_instruction_walk_must_include_user_config(self):
        """N13: a walk run without --cfg misses CFG/CLAUDE.md and its imports; G0 seeds its own walk."""
        cfg = os.path.join(self.f.home, ".claude")
        write(os.path.join(cfg, "CLAUDE.md"), "@design-rules.md\n")
        write(os.path.join(cfg, "design-rules.md"), "Match the frame exactly.\n")
        res = G.run_gate(self.f.run, "G0")
        self.assertEqual(failing(res), ["Every repo in scope scanned for project files; none missing"])
        probs = " ".join(next(c for c in res["checks"] if not c["pass"])["value"]["problems"])
        self.assertIn("design-rules.md", probs)

    def test_g0_secret_findings_need_the_persons_acknowledgement(self):
        """M5: possible secrets are counted at P0 and shown to the person before G0 passes."""
        scan = load(self.f.p("preflight", "secret-scan.json"))
        scan["findings"] = {"anthropic-key": 1}
        write(self.f.p("preflight", "secret-scan.json"), json.dumps(scan))
        name = "Secret scan over transcripts, history and instruction files; findings shown to the person"
        self.assertEqual(failing(G.run_gate(self.f.run, "G0")), [name])
        self.f.state["approvals"].append({"topic": "secrets", "words": "I'll rotate it today.", "at": "x"})
        self.f.save_state()
        self.assertEqual(failing(G.run_gate(self.f.run, "G0")), [])
        os.remove(self.f.p("preflight", "secret-scan.json"))
        self.assertEqual(failing(G.run_gate(self.f.run, "G0")), [name])

    def test_g1_memory_items_must_be_backed_up(self):
        """N17: memory files can change at G2 apply, so they are in the backup like docs."""
        self.f.fill_always_on()
        mem = os.path.join(self.f.home, ".claude", "projects", "p", "memory", "MEMORY.md")
        write(mem, "notes\n")
        self.f.save_items(self.f.items() + [{"id": "mem:p:MEMORY.md", "kind": "memory", "source": "user",
                                             "path": mem, "sha256": "h", "always_on_tokens": 2,
                                             "on_invoke_tokens": 0}])
        self.f.refresh_feasibility()
        self.assertEqual(failing(G.run_gate(self.f.run, "G1")), [ITEM_ROW])

    def test_g1_feasibility_mode_rules(self):
        """B1: the verdict is recomputed; the mode must be possible under it and come from the person."""
        self.f.fill_always_on()
        self.assertEqual(failing(G.run_gate(self.f.run, "G1")), [])
        self.f.state["mode"]["name"] = "partial"
        self.f.save_state()
        self.assertEqual(failing(G.run_gate(self.f.run, "G1")), [FEAS_ROW])  # partial names nothing
        self.f.state["mode"]["items"] = ["sk:proj-r1:review-pr"]
        self.f.save_state()
        self.assertEqual(failing(G.run_gate(self.f.run, "G1")), [])
        stored = load(self.f.p("inventory", "feasibility.json"))
        stored["verdict"] = "full-possible" if stored["verdict"] != "full-possible" else "impossible"
        write(self.f.p("inventory", "feasibility.json"), json.dumps(stored))
        self.assertEqual(failing(G.run_gate(self.f.run, "G1")), [FEAS_ROW])

    def test_feasibility_impossible_without_git_repo_forbids_full(self):
        """B1: no git repo in scope -> impossible; only triage-only may be chosen."""
        self.f.fill_always_on()
        shutil.rmtree(os.path.join(self.f.repo, ".git"))
        res = self.f.refresh_feasibility()
        self.assertEqual((res["verdict"], res["recommended_mode"]), ("impossible", "triage-only"))
        self.assertFalse(res["modes"]["full"]["possible"])
        self.f.state["mode"]["name"] = "full"
        self.f.save_state()
        self.assertIn(FEAS_ROW, failing(G.run_gate(self.f.run, "G1")))

    def test_feasibility_small_setup_is_not_worthwhile(self):
        """B1: the teammate-3 shape (one small doc, a few sessions, 5 days) -> not worthwhile, triage-only."""
        f = {"skills_agents_testable": 0, "prose_always_on_tokens": 55, "prose_groups_estimated": 1,
             "always_on_tokens": 55, "window_days": 5, "typed_sessions": 8, "repos_in_scope": 1, "git_repos": 1,
             "real_task_candidates": 6, "usage_events": 0, "flows_in_scope": 0, "ceiling_usd": 25}
        prereg = F.analyze.load_yaml(os.path.join(os.path.dirname(os.path.dirname(HERE)), "templates",
                                                  "preregistration.yaml"))
        res = F.verdict(f, prereg)
        self.assertEqual((res["verdict"], res["recommended_mode"]), ("not-worthwhile", "triage-only"))
        self.assertEqual(len(res["reasons"]), 3)
        self.assertGreater(res["modes"]["full"]["runs"], 1000)
        self.assertGreater(res["modes"]["full"]["cost_usd"][0], 25)
        big = dict(f, skills_agents_testable=10, prose_groups_estimated=8, window_days=30, typed_sessions=60)
        self.assertEqual(F.verdict(big, prereg)["verdict"], "full-over-ceiling")
        self.assertEqual(F.verdict(dict(big, ceiling_usd=10 ** 6), prereg)["verdict"], "full-possible")

    def test_design_runs_match_analyze(self):
        """feasibility.design_runs must agree with the design analyze.py builds."""
        for k in (1, 3, 4, 7, 8, 15, 16, 31):
            self.assertEqual(F.design_runs(k), len(F.analyze.build_design(k, True)["rows"]), k)


if __name__ == "__main__":
    unittest.main()

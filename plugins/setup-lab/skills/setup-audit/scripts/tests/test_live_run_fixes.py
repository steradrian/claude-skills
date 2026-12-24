"""Gate and feasibility fixes from the first live run (2026-12-24)."""
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import feasibility as F  # noqa: E402
import gatecheck as G  # noqa: E402
from test_gatecheck import SKILL, Fixture, failing, load, write  # noqa: E402

PROJECT_ROW = "Every repo in scope scanned for project files; none missing"
SHARED_ROW = "Every instruction file another tool may read has the person's answer"
CONFIG_ROW = "Audit config confirmed and snapshotted"
PREREG = F.analyze.load_yaml(os.path.join(SKILL, "templates", "preregistration.yaml"))


class Gate(unittest.TestCase):
    def setUp(self):
        self.f = Fixture()
        self.base = self.f.config_text
        self.agents = os.path.join(self.f.home, "AGENTS.md")

    def tearDown(self):
        self.f.close()

    def share(self, loaded):
        self.f.set_config(self.base.replace("  shared_files: {}", (
            f'  shared_files:\n    f1:\n      path: "{self.agents}"\n      read_by: codex\n'
            f'      relation: copy\n      loaded_by_claude: {loaded}')))

    def move_repo_under_home_without_claude_md(self):
        for p in self.f.instr:
            os.remove(p)
        new = os.path.join(self.f.home, "billing-api")
        os.rename(self.f.repo, new)
        old = self.f.repo

        def moved(rows):
            return [{**x, "path": x["path"].replace(old, new)} for x in rows]
        self.f.pf["r1"] = {k: moved(v) for k, v in self.f.pf["r1"].items()}
        self.f.pf["r1"]["instructions"] = []
        self.f.repo, self.f.instr = new, []
        self.f.skills = [p.replace(old, new) for p in self.f.skills]
        self.f.settings, self.f.mcp = self.f.settings.replace(old, new), self.f.mcp.replace(old, new)
        self.base = self.base.replace(old, new)

    def test_parent_agents_md_is_listed_when_no_claude_md_is_loaded(self):
        write(self.agents, "Never push.\n")
        self.move_repo_under_home_without_claude_md()
        write(self.f.p("preflight", "project-files.json"), json.dumps(self.f.pf))
        self.f.write_instruction_files()
        self.f.backup()
        self.share("false")
        res = G.run_gate(self.f.run, "G0")
        self.assertEqual(sorted(failing(res)), sorted([PROJECT_ROW, SHARED_ROW]))
        self.f.pf["parents"] = [{"path": self.agents, "repos": ["r1"], "tracked": None}]
        write(self.f.p("preflight", "project-files.json"), json.dumps(self.f.pf))
        self.f.write_instruction_files()
        self.f.backup(extra=[self.agents])
        self.share("true")
        self.assertEqual(failing(G.run_gate(self.f.run, "G0")), [])
        # A version that does not load AGENTS.md needs no parents entry.
        self.f.agents_md("not-loaded")
        self.assertEqual(G.agents_md_files(self.f.repo, self.f.home, (), "not-loaded"), set())

    def test_agents_md_detection_must_have_run(self):
        os.remove(self.f.p("preflight", "loaded-instructions.json"))
        self.assertEqual(failing(G.run_gate(self.f.run, "G0")), [PROJECT_ROW])

    def test_draft_config_dry_run_never_passes_and_leaves_the_gate_alone(self):
        draft = os.path.join(self.f.lab, "audit-config.yaml")
        write(draft, self.f.config_text.replace("confirmed: true", "confirmed: false"))
        os.remove(self.f.p("audit-config.yaml"))
        res = G.run_gate(self.f.run, "G0", draft)
        self.assertEqual((failing(res), res["pass"]), ([CONFIG_ROW], False))
        self.assertTrue(os.path.isfile(self.f.p("gates", "G0.draft.json")))
        self.assertFalse(os.path.exists(self.f.p("gates", "G0.json")))
        write(draft, self.f.config_text)      # even a config that says confirmed is not a pass as a draft
        self.assertFalse(G.run_gate(self.f.run, "G0", draft)["pass"])
        with self.assertRaises(SystemExit):
            G.run_gate(self.f.run, "G1", draft)

    def test_workspace_sessions_are_task_candidates(self):
        rows = [{"session_id": f"s{i}", "automated": False, "first_typed_sha256": "h", "cwd": self.f.root, "repo": r}
                for i, r in enumerate((self.f.repo, None))]
        write(self.f.p("preflight", "sessions.jsonl"), "".join(json.dumps(r) + "\n" for r in rows))
        self.assertEqual(F.facts(self.f.run)["real_task_candidates"], 1)

    def test_check_writes_a_plan(self):
        self.f.fill_always_on()
        plan = F.check(self.f.run)["modes"]["partial"]["plan"]
        self.assertIsInstance(plan, (dict, type(None)))
        self.assertEqual(load(self.f.p("inventory", "feasibility.json"))["facts"], F.facts(self.f.run))


class Estimates(unittest.TestCase):
    def test_screen_and_confirmation_use_the_same_factors(self):
        parts = F.run_parts(PREREG)
        for sa, prose in ((4, 4), (20, 11), (90, 8), (400, 15)):
            e = F.estimate(PREREG, sa, prose, 0)
            self.assertLessEqual(e["factors"], F.MAX_FACTORS)
            self.assertLessEqual(e["p9_items"], e["factors"])
            self.assertEqual(e["full"]["by_phase"]["P9"], e["p9_items"] * parts["p9_per_item"])
        big, huge = F.estimate(PREREG, 90, 8, 0), F.estimate(PREREG, 400, 8, 0)
        self.assertEqual(big["full"]["by_phase"]["P9"], huge["full"]["by_phase"]["P9"])
        self.assertEqual(big["full"]["p9_members_max"], 90 * parts["p9_per_item"])
        self.assertEqual(F.estimate(PREREG, 20, 11, 0)["full"]["p9_members_max"], 0)

    def test_plan_fits_the_ceiling_and_counts_every_run(self):
        parts = F.run_parts(PREREG)
        cands = [{"item": f"sk:user:s{i}", "kind": "skill", "always_on_tokens": 9 - i, "uses": 1, "contradictions": 0}
                 for i in range(5)]
        plan = F.partial_plan(PREREG, cands, ["sk:core:review"], 500)
        self.assertEqual([c["item"] for c in plan["items"]], ["sk:user:s0"])
        self.assertEqual(plan["flows"], ["sk:core:review"])
        self.assertEqual(plan["runs"], plan["runs_fixed"] + parts["p9_per_item"] + parts["p7_per_item"]
                         + parts["pf_per_flow"])
        self.assertTrue(plan["fits_ceiling"])
        self.assertLessEqual(plan["cost_usd"][0], 0.8 * 500)
        example = F.partial_plan(PREREG, cands, [], 0)
        self.assertEqual((example["fits_ceiling"], len(example["items"])), (False, F.PLAN_ITEMS_OVER_CEILING))
        self.assertIsNone(F.partial_plan(PREREG, [], [], 500))

    def test_large_setup_gets_a_named_affordable_plan(self):
        f = {"skills_agents_testable": 90, "prose_always_on_tokens": 9000, "prose_groups_estimated": 15,
             "window_days": 87, "typed_sessions": 50, "git_repos": 5, "real_task_candidates": 30,
             "flows_in_scope": 0, "ceiling_usd": 500}
        cands = [{"item": "sk:user:a", "kind": "skill", "always_on_tokens": 80, "uses": 3, "contradictions": 0}]
        res = F.verdict(f, PREREG, cands, [])
        self.assertEqual((res["verdict"], res["recommended_mode"]), ("full-over-ceiling", "partial"))
        text = F.to_markdown({**res, "facts": f})
        self.assertIn("| sk:user:a | 80 | 3 | 0 | 412 |", text)
        self.assertIn(str(res["modes"]["partial"]["plan"]["runs"]), text)


class Candidates(unittest.TestCase):
    def test_ranking_merges_copies_and_uses_confirmed_conflicts(self):
        body = ("## Styling\n- Never use inline styles.\n- Use utility classes.\n\n"
                "## Design\n- Always match the Figma frame exactly.\n\n## Tone\nBe short.\n")
        with tempfile.TemporaryDirectory() as d:
            for name in ("CLAUDE.md", "AGENTS.md"):
                write(os.path.join(d, name), body)
            write(os.path.join(d, "SKILL.md"), "---\nname: s\n---\n")
            items = [{"id": "doc:a", "kind": "doc", "path": os.path.join(d, "CLAUDE.md"), "always_on_tokens": 40},
                     {"id": "doc:b", "kind": "doc", "path": os.path.join(d, "AGENTS.md"), "always_on_tokens": 40},
                     {"id": "sk:user:s", "kind": "skill", "path": os.path.join(d, "SKILL.md"), "always_on_tokens": 5,
                      "usage": {"main": 2, "commands": 1}}]
            by = {c["item"]: c for c in F.partial_candidates(items)}
            self.assertEqual(sorted(by), ["doc:a § Design", "doc:a § Styling", "doc:a § Tone", "sk:user:s"])
            self.assertEqual(by["doc:a § Design"]["also_in"], ["doc:b § Design"])
            self.assertEqual([by[f"doc:a § {t}"]["contradictions"] for t in ("Styling", "Design", "Tone")], [1, 1, 0])
            self.assertEqual(by["sk:user:s"]["uses"], 3)
            units = [{"id": "u:a#001", "doc": "doc:a", "section_path": "Tone"}]
            found = F.partial_candidates(items, [{"a": "u:a#001", "b": "u:sk:user:s#002"}], units)
            self.assertEqual({c["item"]: c["contradictions"] for c in found},
                             {"doc:a § Design": 0, "doc:a § Styling": 0, "doc:a § Tone": 1, "sk:user:s": 1})


if __name__ == "__main__":
    unittest.main()

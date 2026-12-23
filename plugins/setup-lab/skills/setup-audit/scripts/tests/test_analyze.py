import math
import os
import random
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import analyze as A  # noqa: E402

PREREG_PATH = os.path.join(HERE, "..", "..", "templates", "preregistration.yaml")
PREREG = A.load_prereg(PREREG_PATH)
B = 2000


def make_set(prefix, n_tasks, reps, score, cost_ratio=1.0, chk=(True, True), drop=None):
    """Deterministic runs + judgments. score(t, r) -> 1 / 0.5 / 0 for *with*.
    chk(t, r) or tuple -> (checks_passed with, checks_passed without).
    drop(t, r) -> None | 'with' | 'without' | 'both' | 'retry-with'."""
    runs, judg = [], []
    rid = [0]

    def row(task, variant, pair, outcome, cost, passed):
        rid[0] += 1
        r = {"run_id": f"{prefix}{rid[0]}", "task_id": task, "variant_id": variant, "rep": 1,
             "pair_id": pair, "arm_order": 1, "outcome": outcome, "priced_cost_usd": cost,
             "checks_passed": passed, "duration_ms": 1000, "usage": {"output": 100},
             "tool_calls": 5, "tool_errors": 0, "simulator_replies": 0}
        runs.append(r)
        return r

    for t in range(n_tasks):
        task = f"{prefix}t{t}"
        for r in range(reps):
            pair = f"{task}p{r}"
            d = drop(t, r) if drop else None
            c = chk(t, r) if callable(chk) else chk
            rw = ro = None
            if d in ("with", "both"):
                row(task, "W", pair, "harness_error", 0, False)
                row(task, "W", pair, "harness_error", 0, False)
            else:
                if d == "retry-with":
                    row(task, "W", pair, "harness_error", 0, False)
                rw = row(task, "W", pair, "ok", cost_ratio, c[0])
            if d in ("without", "both"):
                row(task, "O", pair, "harness_error", 0, False)
                row(task, "O", pair, "harness_error", 0, False)
            else:
                ro = row(task, "O", pair, "ok", 1.0, c[1])
            if rw is None or ro is None:
                continue
            s = score(t, r)
            for order in ((rw["run_id"], ro["run_id"]), (ro["run_id"], rw["run_id"])):
                if s == 0.5:
                    w = "tie"
                else:
                    winner = rw["run_id"] if s == 1 else ro["run_id"]
                    w = "A" if order[0] == winner else "B"
                judg.append({"kind": "pairwise", "runs": [rw["run_id"], ro["run_id"]],
                             "order": list(order), "winner": w, "error": None})
    return runs, judg


def plan(trig, by, candidate="help/hurt", ata=False):
    return {"item": "it", "candidate": candidate, "with_variant": "W", "without_variant": "O",
            "trigger_tasks": trig, "bystander_tasks": by, "applies_to_all": ata}


def tasks(prefix, n):
    return [f"{prefix}t{i}" for i in range(n)]


def alt(t, r):
    return 0.5 if (t + r) % 2 else (1 if t % 2 == 0 else 0)  # S = 0.5 exactly, mixed


class Prereg(unittest.TestCase):
    def test_parse(self):
        c = PREREG["confirm"]
        self.assertEqual(c["max_drop_gap"], 0.05)
        self.assertEqual(c["min_tasks_per_set"], 10)
        self.assertEqual(c["count_margins"], {})
        self.assertEqual(PREREG["noise"]["position_band"], [0.40, 0.60])
        self.assertEqual(PREREG["models"]["judge"], "claude-opus-5-5")
        self.assertIsNone(PREREG["prices"]["source"])
        self.assertEqual(PREREG["seed"], 20261130)
        self.assertIs(PREREG["screen"]["foldover"], True)
        self.assertEqual(c["checks_margin"], 0.20)
        self.assertEqual(c["planning_icc"], 0.3)
        self.assertAlmostEqual(c["decision_level"], 1 - 0.05 / 3, places=4)

    def test_inline_and_quotes(self):
        p = A.parse_prereg_text('a:\n  b: "x # y"   # c\n  d: {e: 1, f: 0.5}\n')
        self.assertEqual(p, {"a": {"b": "x # y", "d": {"e": 1, "f": 0.5}}})

    def test_block_list_refused_inline_list_parsed(self):
        with self.assertRaises(ValueError):
            A.parse_prereg_text("flows:\n  fidelity:\n    - sk:fe-kit:design-to-code\n    - sk:fe-kit:review\n")
        p = A.parse_prereg_text("flows:\n  fidelity: [sk:fe-kit:design-to-code, sk:fe-kit:review]\n")
        self.assertEqual(p["flows"]["fidelity"], ["sk:fe-kit:design-to-code", "sk:fe-kit:review"])


class SampleSizes(unittest.TestCase):
    def test_tables_match_spec(self):
        self.assertEqual({S: A.n_help(S) for S in (0.9, 0.8, 0.75, 0.7, 0.65, 0.6)},
                         {0.9: 10, 0.8: 20, 0.75: 29, 0.7: 47, 0.65: 85, 0.6: 194})
        level = PREREG["confirm"]["decision_level"]  # the help/hurt table of 06
        self.assertEqual({S: A.n_help(S, alpha=1 - level) for S in (0.9, 0.8, 0.75, 0.7, 0.65, 0.6)},
                         {0.9: 14, 0.8: 27, 0.75: 40, 0.7: 63, 0.65: 114, 0.6: 259})
        self.assertEqual([A.n_equivalence(d) for d in (0.2, 0.15, 0.1)], [54, 96, 215])
        self.assertEqual([A.n_noninferiority(d) for d in (0.2, 0.15, 0.1)], [50, 88, 197])

    def test_planned(self):
        p = A.planned_pairs("help/hurt", PREREG)  # planning ICC 0.3 from the prereg
        self.assertEqual((p["trigger"], p["trigger_tasks"], p["bystander"]), (82, 41, 96))
        p = A.planned_pairs("help/hurt", PREREG, 0.1)
        self.assertEqual((p["trigger"], p["trigger_tasks"], p["bystander"]), (70, 35, 96))
        self.assertEqual(A.planned_pairs("absorbed", PREREG)["trigger"], 100)  # capped
        self.assertEqual(A.planned_pairs("applies_to_all", PREREG, 0)["bystander"], 0)


class Pairs(unittest.TestCase):
    def test_combine(self):
        j = lambda order, w: {"order": order, "winner": w, "error": None}
        self.assertEqual(A.combine_orders([j(["w", "o"], "A"), j(["o", "w"], "B")], "w"), 1.0)
        self.assertEqual(A.combine_orders([j(["w", "o"], "B"), j(["o", "w"], "A")], "w"), 0.0)
        # position bias: first shown wins both times -> disagreement -> tie
        self.assertEqual(A.combine_orders([j(["w", "o"], "A"), j(["o", "w"], "A")], "w"), 0.5)
        self.assertEqual(A.combine_orders([j(["w", "o"], "A")], "w"), 0.5)  # missing order
        bad = {"order": ["o", "w"], "winner": "B", "error": "judge_error"}
        self.assertEqual(A.combine_orders([j(["w", "o"], "A"), bad], "w"), 0.5)

    def test_drop_and_retry(self):
        runs, judg = make_set("x", 4, 2, lambda t, r: 1,
                              drop=lambda t, r: {(0, 0): "with", (1, 0): "both",
                                                 (2, 0): "retry-with"}.get((t, r)))
        b = A.build_pairs(runs, judg, "W", "O")
        self.assertEqual(b["planned"], 8)
        self.assertEqual(b["dropped"], {"with": 2, "without": 1})
        self.assertEqual(len(b["pairs"]), 6)  # retried pair kept
        self.assertEqual(b["missing_judgments"], 0)

    def test_metric_directions(self):
        rw = {"priced_cost_usd": 2.0, "checks_passed": True, "tool_calls": 3}
        ro = {"priced_cost_usd": 1.0, "checks_passed": False, "tool_calls": 5}
        self.assertAlmostEqual(A.metric_delta(rw, ro, "cost"), math.log(2))
        self.assertEqual(A.metric_delta(rw, ro, "checks_passed"), 1.0)
        self.assertEqual(A.metric_delta(rw, ro, "tool_calls"), -2)
        self.assertIsNone(A.metric_delta({"priced_cost_usd": 0}, ro, "cost"))


class Labels(unittest.TestCase):
    def md(self, est, ci95, ci90):
        return {"est": est, "ci95": ci95, "ci90": ci90, "ci_decision": ci95}

    def test_metric_label(self):
        L = A.metric_label
        self.assertEqual(L(self.md(-0.2, [-0.3, -0.12], [-0.28, -0.14]), "lower", 0.1, 20, 10), "better")
        self.assertEqual(L(self.md(-0.2, [-0.3, -0.12], [-0.28, -0.14]), "higher", 0.1, 20, 10), "worse")
        self.assertEqual(L(self.md(0.2, [0.12, 0.3], [0.14, 0.28]), "higher", 0.1, 20, 10), "better")
        # interval excludes 0 but estimate inside the margin -> not better
        self.assertEqual(L(self.md(0.05, [0.01, 0.09], [0.02, 0.08]), "higher", 0.1, 20, 10), "equivalent")
        self.assertEqual(L(self.md(0.0, [-0.2, 0.2], [-0.15, 0.15]), "higher", 0.1, 20, 10), "unclear")
        self.assertEqual(L(self.md(0.5, [0.4, 0.6], [0.4, 0.6]), "higher", 0.1, 9, 10), "unclear")
        self.assertEqual(L(self.md(0.0, [-0.01, 0.01], [-0.01, 0.01]), "lower", None, 20, 10), "unclear")

    def test_quality(self):
        Q = A.quality_label
        self.assertEqual(Q(self.md(0.7, [0.6, 0.8], [0.62, 0.78]), 20, 0.15, 10), "Q+")
        self.assertEqual(Q(self.md(0.3, [0.2, 0.4], [0.22, 0.38]), 20, 0.15, 10), "Q-")
        self.assertEqual(Q(self.md(0.5, [0.38, 0.62], [0.4, 0.6]), 20, 0.15, 10), "Q=")
        self.assertEqual(Q(self.md(0.5, [0.3, 0.7], [0.33, 0.67]), 20, 0.15, 10), "Q?")
        self.assertEqual(Q(self.md(0.9, [0.8, 1.0], [0.8, 1.0]), 9, 0.15, 10), "Q?")

    def test_tables(self):
        self.assertEqual(A.objective_summary({"cost": "better", "checks_passed": "unclear"}), "better")
        self.assertEqual(A.objective_summary({"cost": "better", "checks_passed": "worse"}), "mixed")
        self.assertEqual(A.objective_summary({"cost": "equivalent", "checks_passed": "equivalent"}), "equivalent")
        self.assertEqual(A.objective_summary({"cost": "equivalent", "checks_passed": "unclear"}), "unclear")
        self.assertEqual(A.trigger_result("Q+", "unclear"), "better")
        self.assertEqual(A.trigger_result("Q+", "worse"), "mixed")
        self.assertEqual(A.trigger_result("Q-", "better"), "mixed")
        self.assertEqual(A.trigger_result("Q=", "better"), "better")
        self.assertEqual(A.trigger_result("Q=", "unclear"), "inconclusive")
        self.assertEqual(A.trigger_result("Q?", "better"), "inconclusive")
        # new row: Q? with enough tasks and 95% lower bound >= 0.5 - delta, objective better
        self.assertEqual(A.trigger_result("Q?", "better", True), "better")
        self.assertEqual(A.trigger_result("Q?", "unclear", True), "inconclusive")
        self.assertEqual(A.trigger_result("Q?", "worse", True), "inconclusive")
        self.assertEqual(A.bystander_direction("Q?", {"cost": "worse", "checks_passed": "unclear"}), "worse")
        self.assertEqual(A.bystander_direction("Q+", {"cost": "worse", "checks_passed": "unclear"}), "mixed")
        self.assertEqual(A.bystander_direction("Q=", {"cost": "equivalent", "checks_passed": "unclear"}), "not worse")
        self.assertEqual(A.VERDICT["equivalent"]["not worse"], "ABSORBED")
        self.assertEqual(A.VERDICT["inconclusive"]["worse"], "HARMFUL*")
        self.assertEqual(A.VERDICT["worse"]["better"], "TRADEOFF")


class Items(unittest.TestCase):
    def test_checks_only_improvement_is_better_not_worse(self):
        # Required by 04-harness.md: quality equal, only checks passed improves.
        chk = lambda t, r: (True, (t + r) % 2 == 0)  # with always passes, without half
        r1, j1 = make_set("a", 20, 2, lambda t, r: 0.5, chk=chk)
        r2, j2 = make_set("b", 48, 2, alt)
        rec = A.analyze_item(plan(tasks("a", 20), tasks("b", 48)), r1 + r2, j1 + j2, PREREG, B=B)
        t = rec["trigger"]
        self.assertEqual(t["quality"], "Q=")
        self.assertEqual(t["objective"]["checks_passed"]["label"], "better")
        self.assertEqual(t["result"], "better")
        self.assertEqual(rec["verdict"], "KEEP")

    def test_checks_only_improvement_with_wide_quality_interval(self):
        # Q? (interval too wide for Q=) but lower bound >= 0.5 - delta and checks clearly better
        chk = lambda t, r: (True, (t + r) % 2 == 0)
        score = lambda t, r: 1 if t < 12 else 0  # S = 0.6, per-task means 1 or 0
        r1, j1 = make_set("a", 20, 2, score, chk=chk)
        r2, j2 = make_set("b", 48, 2, alt)
        rec = A.analyze_item(plan(tasks("a", 20), tasks("b", 48)), r1 + r2, j1 + j2, PREREG, B=B)
        t = rec["trigger"]
        self.assertEqual(t["quality"], "Q?")
        self.assertGreaterEqual(t["ci95"][0], 0.5 - PREREG["confirm"]["delta_trigger"])
        self.assertEqual(t["objective"]["checks_passed"]["label"], "better")
        self.assertEqual(t["result"], "better")
        self.assertEqual(rec["verdict"], "KEEP")

    def test_decision_level_from_prereg(self):
        r1, j1 = make_set("a", 26, 2, alt)
        r2, j2 = make_set("b", 48, 2, alt)
        rec = A.analyze_item(plan(tasks("a", 26), tasks("b", 48)), r1 + r2, j1 + j2, PREREG, B=B)
        t = rec["trigger"]
        self.assertAlmostEqual(t["decision_level"], PREREG["confirm"]["decision_level"])
        self.assertLessEqual(t["ci_decision"][0], t["ci95"][0])
        self.assertGreaterEqual(t["ci_decision"][1], t["ci95"][1])

    def test_provenance(self):
        r1, j1 = make_set("a", 26, 2, lambda t, r: 1 if t < 13 else 0.5)
        r2, j2 = make_set("b", 48, 2, alt)
        p = plan(tasks("a", 26), tasks("b", 48))
        p["provenance"] = {t: ("real" if i < 13 else "synthetic") for i, t in enumerate(tasks("a", 26))}
        p["provenance"].update({t: "handpicked" for t in tasks("b", 48)})
        rec = A.analyze_item(p, r1 + r2, j1 + j2, PREREG, B=B)
        bp = rec["trigger"]["by_provenance"]
        self.assertEqual((bp["real"]["tasks"], bp["real"]["S"]), (13, 1.0))
        self.assertEqual((bp["synthetic"]["pairs"], bp["synthetic"]["S"]), (26, 0.5))
        self.assertEqual(rec["bystander"]["by_provenance"]["handpicked"]["tasks"], 48)
        self.assertIn("verdict_without_synthetic", rec)
        self.assertIsNotNone(rec["changes_without_synthetic"])

    def test_cost_increase_on_bystander_is_tradeoff(self):
        r1, j1 = make_set("a", 26, 2, lambda t, r: 1 if (t + r) % 4 else 0.5)
        r2, j2 = make_set("b", 48, 2, alt, cost_ratio=1.3)
        rec = A.analyze_item(plan(tasks("a", 26), tasks("b", 48)), r1 + r2, j1 + j2, PREREG, B=B)
        self.assertEqual(rec["bystander"]["objective"]["cost"]["label"], "worse")
        self.assertEqual(rec["verdict"], "TRADEOFF")

    def test_absorbed_and_max_S(self):
        r1, j1 = make_set("a", 50, 2, alt)
        r2, j2 = make_set("b", 48, 2, alt)
        rec = A.analyze_item(plan(tasks("a", 50), tasks("b", 48), "absorbed"), r1 + r2, j1 + j2, PREREG, B=B)
        self.assertEqual(rec["verdict"], "ABSORBED")
        self.assertEqual(rec["absorbed_max_S"], rec["trigger"]["ci90"][1])

    def test_absorbed_not_leaning(self):
        r1, j1 = make_set("a", 50, 2, alt)
        r2, j2 = make_set("b", 48, 2, alt)
        rec = A.analyze_item(plan(tasks("a", 50), tasks("b", 48), "absorbed"), r1 + r2, j1 + j2, PREREG, B=B)
        self.assertEqual(rec["verdict"], "ABSORBED")
        self.assertFalse(rec["leans_helpful"])

    def test_absorbed_leans_helpful(self):
        # S = 0.56: equivalent within delta 0.15, but the point estimate leans toward help.
        r1, j1 = make_set("a", 50, 2, lambda t, r: 1 if (t * 7 + r * 3) % 9 < 5 else 0)
        r2, j2 = make_set("b", 48, 2, alt)
        rec = A.analyze_item(plan(tasks("a", 50), tasks("b", 48), "absorbed"), r1 + r2, j1 + j2, PREREG, B=B)
        self.assertEqual(rec["verdict"], "ABSORBED")
        self.assertGreaterEqual(rec["trigger"]["S"], PREREG["confirm"]["leans_helpful_S"])
        self.assertTrue(rec["leans_helpful"])

    def test_leans_helpful_rule(self):
        c = PREREG["confirm"]
        self.assertEqual((c["leans_helpful_S"], c["leans_helpful_upper"]), (0.55, 0.60))
        lh = A.leans_helpful
        self.assertTrue(lh("ABSORBED", {"S": 0.55, "ci90": [0.45, 0.62]}, c))
        self.assertTrue(lh("ABSORBED", {"S": 0.52, "ci90": [0.40, 0.65]}, c))
        self.assertFalse(lh("ABSORBED", {"S": 0.549, "ci90": [0.45, 0.599]}, c))
        self.assertFalse(lh("KEEP", {"S": 0.70, "ci90": [0.60, 0.80]}, c))
        self.assertFalse(lh("INCONCLUSIVE", {"S": 0.58, "ci90": [0.40, 0.75]}, c))
        self.assertFalse(lh("ABSORBED", {"S": None, "ci90": None}, c))

    def test_min_tasks(self):
        r1, j1 = make_set("a", 9, 2, lambda t, r: 1)
        r2, j2 = make_set("b", 48, 2, alt)
        rec = A.analyze_item(plan(tasks("a", 9), tasks("b", 48)), r1 + r2, j1 + j2, PREREG, B=B)
        self.assertEqual(rec["trigger"]["quality"], "Q?")
        self.assertEqual(rec["trigger"]["objective"]["cost"]["label"], "unclear")
        self.assertEqual(rec["verdict"], "INCONCLUSIVE")

    def test_drop_gap(self):
        r1, j1 = make_set("a", 26, 2, lambda t, r: 1, drop=lambda t, r: "with" if t < 5 and r == 0 else None)
        r2, j2 = make_set("b", 48, 2, alt, drop=lambda t, r: "with" if t < 5 and r == 0 else None)
        rec = A.analyze_item(plan(tasks("a", 26), tasks("b", 48)), r1 + r2, j1 + j2, PREREG, B=B)
        self.assertAlmostEqual(rec["drop_gap"], 10 / 148)
        self.assertEqual(rec["verdict"], "INCONCLUSIVE")

    def test_harmful_star_note(self):
        r1, j1 = make_set("a", 26, 2, lambda t, r: 1 if t % 2 == 0 else 0)
        r2, j2 = make_set("b", 48, 2, lambda t, r: 0 if (t + r) % 3 == 0 else 0.5)
        rec = A.analyze_item(plan(tasks("a", 26), tasks("b", 48)), r1 + r2, j1 + j2, PREREG, B=B)
        self.assertEqual(rec["bystander"]["quality"], "Q-")
        self.assertEqual(rec["verdict"], "HARMFUL")
        self.assertIn("costs elsewhere", rec["notes"])

    def test_applies_to_all(self):
        r1, j1 = make_set("a", 50, 2, alt)
        rec = A.analyze_item(plan(tasks("a", 50), [], "applies_to_all", True), r1, j1, PREREG, B=B)
        self.assertEqual(rec["bystander"]["direction"], "not worse")
        self.assertEqual(rec["verdict"], "ABSORBED")

    def test_transcript_only_sensitivity(self):
        r1, j1 = make_set("a", 26, 2, lambda t, r: 1 if t < 10 else 0.5)
        r2, j2 = make_set("b", 48, 2, alt)
        p = plan(tasks("a", 26), tasks("b", 48))
        p["transcript_only_tasks"] = tasks("a", 10)
        rec = A.analyze_item(p, r1 + r2, j1 + j2, PREREG, B=B)
        self.assertEqual(rec["verdict"], "KEEP")
        self.assertTrue(rec["changes_without_transcript_only"])

    def test_interim(self):
        r1, j1 = make_set("a", 13, 2, lambda t, r: 1 if (t + r) % 5 else 0.5)
        p = plan(tasks("a", 13), [])
        self.assertTrue(A.interim_look(p, r1, j1, PREREG, B=10000)["stop"])
        r2, j2 = make_set("b", 13, 2, alt)
        self.assertFalse(A.interim_look(plan(tasks("b", 13), []), r2, j2, PREREG, B=10000)["stop"])

    def test_interim_tops_up_when_icc_is_larger(self):
        # every task's two pairs agree -> ICC ~1 -> design effect 2 -> 63 x 2 = 126, capped at 100 pairs
        r1, j1 = make_set("a", 16, 2, lambda t, r: 1 if t % 2 == 0 else 0)
        res = A.interim_look(plan(tasks("a", 16), []), r1, j1, PREREG, B=2000)
        self.assertGreater(res["icc_trigger"], PREREG["confirm"]["planning_icc"])
        self.assertEqual(res["planned_after_interim"]["trigger"], 100)
        # a negative ICC never lowers the plan
        r2, j2 = make_set("b", 16, 2, lambda t, r: 1 if r == 0 else 0)
        res = A.interim_look(plan(tasks("b", 16), []), r2, j2, PREREG, B=2000)
        self.assertEqual(res["planned_after_interim"]["trigger"], 82)


class Bootstrap(unittest.TestCase):
    def test_percentile(self):
        vals = list(range(10000))
        self.assertEqual(A._percentile(vals, 0.95), [250, 9749])
        self.assertEqual(A._percentile(vals, 0.999), [5, 9994])

    def test_reproducible(self):
        r, j = make_set("a", 12, 2, alt)
        p = A.build_pairs(r, j, "W", "O")["pairs"]
        x = A.cluster_bootstrap(p, ["cost"], 500, random.Random("s"))
        y = A.cluster_bootstrap(p, ["cost"], 500, random.Random("s"))
        self.assertEqual(x["S"], y["S"])

    def test_icc(self):
        self.assertAlmostEqual(A.icc_oneway([[1, 1], [0, 0], [1, 1], [0, 0]]), 1.0)
        self.assertLess(abs(A.icc_oneway([[1, 0], [0, 1], [1, 0], [0, 1]]) + 1), 1e-9)


class Design(unittest.TestCase):
    def test_hadamard_and_checks(self):
        for k, fold, runs in ((15, False, 16), (12, True, 32), (31, False, 32), (24, True, 64)):
            d = A.build_design(k, fold, None if fold else 7)
            self.assertEqual(len(d["rows"]), runs)
            ok, txt = A.check_design(d)
            self.assertTrue(ok, txt)
            for j in range(k):
                self.assertEqual(sum(1 for r in d["rows"] if r[j] == 1), runs // 2)
        with self.assertRaises(ValueError):
            A.build_design(32)

    def test_design_size_scales_with_factors(self):
        """M4: the smallest Sylvester design that holds k factors, not H16 for every small k."""
        for k, name, runs in ((1, "H4", 8), (3, "H4", 8), (4, "H8", 16), (7, "H8", 16), (8, "H16", 32),
                              (15, "H16", 32), (16, "H32", 64), (31, "H32", 64)):
            d = A.build_design(k, True)
            self.assertEqual((d["name"], len(d["rows"])), (name, runs), k)
            ok, txt = A.check_design(d)
            self.assertTrue(ok, txt)
            self.assertIn("interactions: 0", txt)
        with self.assertRaises(ValueError):
            A.build_design(0)

    def test_aliasing_foldover(self):
        d = A.build_design(3, True)
        half = len(d["rows"]) // 2
        d_nofold = {"name": d["name"], "k": 3, "foldover": False,
                    "rows": [r[:3] for r in d["rows"][:half]]}  # columns 1-3 in Sylvester order
        _, txt = A.check_design(d_nofold)
        self.assertIn("factor 3 = +factor 1 x factor 2", txt)
        _, txt = A.check_design(d)
        self.assertIn("interactions: 0", txt)

    def test_no_foldover_needs_seed_and_shuffles(self):
        with self.assertRaises(ValueError):
            A.build_design(12, False)
        d1 = A.build_design(12, False, PREREG["seed"])
        d2 = A.build_design(12, False, PREREG["seed"])
        self.assertEqual(d1["columns"], d2["columns"])
        self.assertNotEqual(d1["columns"], list(range(1, 13)))
        ok, txt = A.check_design(d1)
        self.assertTrue(ok, txt)
        self.assertIn("factor -> Hadamard column", txt)

    def test_bad_design_fails(self):
        d = A.build_design(4, False, 7)
        d["rows"][0][0] = -d["rows"][0][0]
        ok, _ = A.check_design(d)
        self.assertFalse(ok)

    def test_effect_recovery(self):
        d = A.build_design(5, True)
        scores = {f"t{t}": [5 + 1.0 * (r[2] == 1) + (t % 3) for r in d["rows"]] for t in range(12)}
        res = A.factorial_effects(d, scores, 500, random.Random(1), q=0.1)
        self.assertAlmostEqual(res[2]["est"], 1.0)
        self.assertTrue(res[2]["bh_flag"])
        self.assertTrue(all(abs(f["est"]) < 1e-12 for i, f in enumerate(res) if i != 2))


class MultipleTesting(unittest.TestCase):
    def test_bh(self):
        p = [0.001, 0.008, 0.039, 0.041, 0.042, 0.06, 0.074, 0.205, 0.212, 0.216]
        self.assertEqual(A.bh(p, 0.05), [True, True] + [False] * 8)
        self.assertEqual(sum(A.bh(p, 0.10)), 6)

    def test_sign(self):
        self.assertAlmostEqual(A.sign_test_p([1] * 5), 0.0625)
        self.assertEqual(A.sign_test_p([0, 0]), 1.0)
        self.assertAlmostEqual(A.sign_test_p([1, -1, 1, -1]), 1.0)

    def test_not_firing(self):
        self.assertEqual(A.trigger_status(0.4, 0.0, PREREG), "NOT_FIRING")
        self.assertEqual(A.trigger_status(0.6, 0.3, PREREG), "FALSE_FIRE")
        self.assertEqual(A.trigger_status(0.5, 0.2, PREREG), "OK")


def fid_rows(n_tasks, reps, adh, cost=lambda v, t, r: 1.0, variants=("cur", "con"), drop=None):
    """adh(variant, t, r) -> adherence; drop(variant, t, r) -> True drops that run."""
    rows = []
    for v in variants:
        for t in range(n_tasks):
            for r in range(reps):
                rows.append({"run_id": f"{v}{t}{r}", "flow": "design", "task_id": f"t{t}", "rep": r,
                             "variant": v, "outcome": "harness_error" if drop and drop(v, t, r) else "ok",
                             "adherence": adh(v, t, r), "priced_cost_usd": cost(v, t, r),
                             "families": {"measured": [round((adh(v, t, r) or 0) * 10), 10]}})
    return rows


class Fidelity(unittest.TestCase):
    def test_prereg_notes(self):
        f = PREREG["fidelity"]
        n = A.n_paired_mean(f["min_delta"], f["planning_sd"], alpha=1 - f["decision_level"])
        self.assertEqual(n, 27)
        self.assertGreaterEqual(f["tasks_per_flow"], n)
        self.assertGreaterEqual(A.wilson(28, 30)[0], f["grader_min_detection"])
        self.assertLess(A.wilson(27, 30)[0], f["grader_min_detection"])
        self.assertLessEqual(A.wilson(1, 30)[1], f["grader_max_false_flag"])
        self.assertGreater(A.wilson(2, 30)[1], f["grader_max_false_flag"])
        self.assertEqual(A.wilson(0, 0), (0.0, 1.0))

    def test_grader_validation(self):
        def recs(fam, det, plants, ff, clean):
            return ([{"family": fam, "kind": "plant", "flagged": i < det} for i in range(plants)]
                    + [{"family": fam, "kind": "clean", "flagged": i < ff} for i in range(clean)])
        ok = A.grader_validation(recs("design.drift", 30, 30, 0, 30), PREREG)
        self.assertTrue(ok["pass"])
        weak = A.grader_validation(recs("design.drift", 30, 30, 0, 30) + recs("review.recall", 27, 30, 0, 30),
                                   PREREG)
        self.assertFalse(weak["pass"])
        self.assertFalse(weak["families"]["review.recall"]["passed"])
        noisy = A.grader_validation(recs("fix.scope", 30, 30, 2, 30), PREREG)
        self.assertFalse(noisy["pass"])
        few = A.grader_validation(recs("fix.scope", 20, 20, 0, 30), PREREG)
        self.assertIn("plants 20 < 30", few["families"]["fix.scope"]["reasons"])
        self.assertFalse(A.grader_validation([], PREREG)["pass"])

    def test_rate_and_full_rate(self):
        rows = fid_rows(12, 2, lambda v, t, r: 1.0 if t % 2 == 0 else 0.5)
        res = A.fidelity_rate(rows, "design", "cur", PREREG, B)
        self.assertAlmostEqual(res["rate"], 0.75)
        self.assertAlmostEqual(res["full_rate"], 0.5)
        self.assertEqual((res["tasks"], res["runs"]), (12, 24))
        lo, hi = res["ci95"]
        self.assertTrue(lo < 0.75 < hi)
        fam = A.fidelity_rate(rows, "design", "cur", PREREG, B, family="measured")
        self.assertAlmostEqual(fam["rate"], 0.75)

    def test_contract_better_is_adopt(self):
        rng = random.Random(1)
        noise = {(v, t, r): rng.uniform(-0.05, 0.05) for v in ("cur", "con") for t in range(30) for r in range(2)}
        rows = fid_rows(30, 2, lambda v, t, r: (0.85 if v == "con" else 0.55) + noise[(v, t, r)])
        res = A.fidelity_compare(rows, "design", "cur", "con", PREREG, B)
        self.assertEqual(res["adherence_delta"]["label"], "better")
        self.assertEqual(res["outcome"], "ADOPT")
        self.assertAlmostEqual(res["adherence_delta"]["est"], 0.30, delta=0.03)

    def test_better_but_costlier_is_tradeoff(self):
        rows = fid_rows(30, 2, lambda v, t, r: 0.9 if v == "con" else 0.5,
                        cost=lambda v, t, r: 2.0 if v == "con" else 1.0)
        self.assertEqual(A.fidelity_compare(rows, "design", "cur", "con", PREREG, B)["outcome"], "TRADEOFF")

    def test_cheaper_tier_that_holds_is_adopt(self):
        rows = fid_rows(30, 2, lambda v, t, r: 0.8, cost=lambda v, t, r: 0.4 if v == "con" else 1.0)
        res = A.fidelity_compare(rows, "design", "cur", "con", PREREG, B)
        self.assertEqual(res["adherence_delta"]["label"], "equivalent")
        self.assertEqual(res["cost_log_ratio"]["label"], "better")
        self.assertEqual(res["outcome"], "ADOPT")

    def test_worse_is_reject_and_few_tasks_inconclusive(self):
        rows = fid_rows(30, 2, lambda v, t, r: 0.4 if v == "con" else 0.8)
        self.assertEqual(A.fidelity_compare(rows, "design", "cur", "con", PREREG, B)["outcome"], "REJECT")
        rows = fid_rows(5, 2, lambda v, t, r: 0.9 if v == "con" else 0.5)
        self.assertEqual(A.fidelity_compare(rows, "design", "cur", "con", PREREG, B)["outcome"], "INCONCLUSIVE")

    def test_drop_gap_and_grader_errors(self):
        rows = fid_rows(30, 2, lambda v, t, r: 0.9 if v == "con" else 0.5,
                        drop=lambda v, t, r: v == "con" and t < 4)
        res = A.fidelity_compare(rows, "design", "cur", "con", PREREG, B)
        self.assertEqual(res["dropped"], {"base": 0, "variant": 8})
        self.assertEqual(res["outcome"], "INCONCLUSIVE")
        rows = fid_rows(30, 2, lambda v, t, r: None if (v == "cur" and t == 0) else 0.7)
        self.assertEqual(A.fidelity_compare(rows, "design", "cur", "con", PREREG, B)["dropped"]["base"], 2)

    def test_analyze_fidelity_validity(self):
        rows = fid_rows(12, 2, lambda v, t, r: 0.7)
        plan_ = {"flow": "design", "base_variant": "cur", "variants": {"contract": "con"},
                 "families": ["measured"], "gf1_pass": False}
        res = A.analyze_fidelity(plan_, rows, PREREG, B)
        self.assertFalse(res["valid"])
        self.assertIn("contract", res["comparisons"])
        self.assertIn("current", res["rates"])


if __name__ == "__main__":
    unittest.main()

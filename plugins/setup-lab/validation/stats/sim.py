#!/usr/bin/env python3
"""Monte Carlo validation of analyze.py against synthetic data with known truth.

python3 sim.py [--reps N] [--boot B] [--only name,name] [--workers W]
Writes results.json and results.md next to this file.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import random
import sys
import time
from collections import Counter
from multiprocessing import Pool

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "skills", "setup-audit", "scripts"))
sys.path.insert(0, HERE)

import analyze as A  # noqa: E402
import gen as G  # noqa: E402

PREREG = A.load_prereg(os.path.join(HERE, "..", "..", "skills", "setup-audit", "templates",
                                    "preregistration.yaml"))
PRIMARY_ONLY = {k: A.METRICS[k] for k in A.PRIMARY}
SU_ICC10, SU_ICC30 = 0.42, 0.88       # sigma_u giving pair-score ICC ~0.10 / ~0.30
BOOT = 10000

# planned sizes at the prereg planning ICC (confirm.planning_icc 0.3, deff 1.3):
# help/hurt 82 pairs (41 tasks), absorbed 100 (capped, 50 tasks).
# Results before 2026-12-23 (results.json) used planning ICC 0.10: 26 / 50 tasks.
HH_TASKS = A.planned_pairs("help/hurt", PREREG)["trigger_tasks"]
AB_TASKS = A.planned_pairs("absorbed", PREREG)["trigger_tasks"]
BY_TASKS = PREREG["confirm"]["confirm_bystander_tasks"]


def S(**kw):
    return kw


# ----------------------------------------------------------------- verdict scenarios
# Each: candidate, trigger SetParams kwargs, bystander kwargs (None for applies_to_all),
# expected (text), and the verdict(s) whose rate is the headline.
VERDICT_SCENARIOS = {
    "inert_hh": dict(cand="help/hurt", trig=S(n_tasks=HH_TASKS), by=S(n_tasks=BY_TASKS),
                     expect="KEEP <= 5%, HARMFUL <= 5%", key=["KEEP", "HARMFUL"]),
    "inert_hh_icc30": dict(cand="help/hurt",
                           trig=S(n_tasks=HH_TASKS, sigma_u=SU_ICC30, cost_sd_task=0.2),
                           by=S(n_tasks=BY_TASKS, sigma_u=SU_ICC30, cost_sd_task=0.2),
                           expect="KEEP <= 5%, HARMFUL <= 5% (heterogeneous, mean S=0.5)",
                           key=["KEEP", "HARMFUL"]),
    "inert_absorbed": dict(cand="absorbed", trig=S(n_tasks=AB_TASKS), by=S(n_tasks=BY_TASKS),
                           expect="ABSORBED ~80%", key=["ABSORBED"]),
    "inert_absorbed_hichk": dict(cand="absorbed", trig=S(n_tasks=AB_TASKS, chk_base=3.5),
                                 by=S(n_tasks=BY_TASKS, chk_base=3.5),
                                 expect="ABSORBED ~80% (checks pass ~95%)", key=["ABSORBED"]),
    "inert_absorbed_icc30": dict(cand="absorbed",
                                 trig=S(n_tasks=AB_TASKS, sigma_u=SU_ICC30),
                                 by=S(n_tasks=BY_TASKS, sigma_u=SU_ICC30),
                                 expect="ABSORBED (lower: deff 1.3 -> 125 capped at 100)",
                                 key=["ABSORBED"]),
    "inert_ata": dict(cand="applies_to_all", trig=S(n_tasks=AB_TASKS), by=None,
                      expect="ABSORBED ~80%", key=["ABSORBED"]),
    "help_S0.6": dict(cand="help/hurt", trig=S(n_tasks=HH_TASKS, S=0.6, sigma_u=SU_ICC10),
                      by=S(n_tasks=BY_TASKS), expect="KEEP power ~25% (table needs 194)",
                      key=["KEEP"]),
    "help_S0.7": dict(cand="help/hurt", trig=S(n_tasks=HH_TASKS, S=0.7, sigma_u=SU_ICC10),
                      by=S(n_tasks=BY_TASKS), expect="KEEP ~80%", key=["KEEP"]),
    "help_S0.7_icc0_48pairs": dict(cand="help/hurt", trig=S(n_tasks=24, S=0.7),
                                   by=S(n_tasks=BY_TASKS),
                                   expect="KEEP ~80% (table n=47, no clustering)", key=["KEEP"]),
    "help_S0.9": dict(cand="help/hurt", trig=S(n_tasks=HH_TASKS, S=0.9, sigma_u=SU_ICC10),
                      by=S(n_tasks=BY_TASKS), expect="KEEP ~100%", key=["KEEP"]),
    "harm_S0.3": dict(cand="help/hurt", trig=S(n_tasks=HH_TASKS, S=0.3, sigma_u=SU_ICC10),
                      by=S(n_tasks=BY_TASKS), expect="HARMFUL ~80%", key=["HARMFUL"]),
    "tradeoff": dict(cand="help/hurt", trig=S(n_tasks=HH_TASKS, S=0.75, sigma_u=SU_ICC10),
                     by=S(n_tasks=BY_TASKS, cost_effect=0.25),
                     expect="TRADEOFF (bystander cost +28%)", key=["TRADEOFF"]),
    "objective_only": dict(cand="help/hurt",
                           trig=S(n_tasks=HH_TASKS, chk_base=0.5, chk_shift=1.5),
                           by=S(n_tasks=BY_TASKS),
                           expect="KEEP (checks +26 pts, quality equal)", key=["KEEP"]),
    "objective_only_absorbed_n": dict(cand="absorbed",
                                      trig=S(n_tasks=AB_TASKS, chk_base=0.5, chk_shift=1.5),
                                      by=S(n_tasks=BY_TASKS),
                                      expect="KEEP (same, at 100 pairs)", key=["KEEP"]),
    "heavy_ties_inert_absorbed": dict(cand="absorbed", trig=S(n_tasks=AB_TASKS, tie_c=0.9),
                                      by=S(n_tasks=BY_TASKS, tie_c=0.9),
                                      expect="ABSORBED >= 80% (ties shrink variance)",
                                      key=["ABSORBED"]),
    "heavy_ties_inert_hh": dict(cand="help/hurt", trig=S(n_tasks=HH_TASKS, tie_c=0.9),
                                by=S(n_tasks=BY_TASKS, tie_c=0.9),
                                expect="KEEP, HARMFUL <= 5%", key=["KEEP", "HARMFUL"]),
    "heavy_ties_help_S0.6": dict(cand="help/hurt",
                                 trig=S(n_tasks=HH_TASKS, S=0.6, tie_c=0.9, sigma_u=SU_ICC10),
                                 by=S(n_tasks=BY_TASKS, tie_c=0.9),
                                 expect="KEEP > no-tie S=0.6 power", key=["KEEP"]),
    "posbias_inert_hh": dict(cand="help/hurt", trig=S(n_tasks=HH_TASKS, beta=0.5),
                             by=S(n_tasks=BY_TASKS, beta=0.5),
                             expect="KEEP, HARMFUL <= 5% (bias cancels)", key=["KEEP", "HARMFUL"]),
    "posbias_help_same_eta": dict(cand="help/hurt", trig="POSBIAS_HELP", by=S(n_tasks=BY_TASKS, beta=0.5),
                                  expect="KEEP lower than help_S0.7 (S shrinks)", key=["KEEP"]),
    "icc30_help_S0.7_planned_icc0.1": dict(cand="help/hurt",
                                           trig=S(n_tasks=35, S=0.7, sigma_u=SU_ICC30),
                                           by=S(n_tasks=BY_TASKS),
                                           expect="KEEP < 80% (deff underestimated)", key=["KEEP"]),
    "icc30_help_S0.7_planned_icc0.3": dict(cand="help/hurt",
                                           trig=S(n_tasks=HH_TASKS, S=0.7, sigma_u=SU_ICC30),
                                           by=S(n_tasks=BY_TASKS),
                                           expect="KEEP ~80% (deff 1.3 -> 82 pairs)", key=["KEEP"]),
    "icc30_help_S0.7_planned_T5icc0": dict(cand="help/hurt",
                                           trig=S(n_tasks=32, S=0.7, sigma_u=SU_ICC30),
                                           by=S(n_tasks=BY_TASKS),
                                           expect="KEEP < 80% (T5 A/A ICC ~0 -> 64 pairs)",
                                           key=["KEEP"]),
    "drops_unequal": dict(cand="help/hurt",
                          trig=S(n_tasks=HH_TASKS, S=0.7, sigma_u=SU_ICC10, drop_with=0.10, drop_without=0.01),
                          by=S(n_tasks=BY_TASKS, drop_with=0.10, drop_without=0.01),
                          expect="INCONCLUSIVE ~100% (gap 0.09)", key=["INCONCLUSIVE"]),
    "drops_equal_5pct": dict(cand="help/hurt",
                             trig=S(n_tasks=HH_TASKS, S=0.7, sigma_u=SU_ICC10, drop_with=0.05, drop_without=0.05),
                             by=S(n_tasks=BY_TASKS, drop_with=0.05, drop_without=0.05),
                             expect="drop rule should rarely fire", key=["INCONCLUSIVE", "KEEP"]),
    "drops_equal_2pct": dict(cand="help/hurt",
                             trig=S(n_tasks=HH_TASKS, S=0.7, sigma_u=SU_ICC10, drop_with=0.02, drop_without=0.02),
                             by=S(n_tasks=BY_TASKS, drop_with=0.02, drop_without=0.02),
                             expect="drop rule should rarely fire", key=["INCONCLUSIVE", "KEEP"]),
    "small_set_8_tasks_S0.8": dict(cand="help/hurt", trig=S(n_tasks=8, S=0.8, sigma_u=SU_ICC10),
                                   by=S(n_tasks=BY_TASKS),
                                   expect="INCONCLUSIVE (Q? by min_tasks rule)", key=["INCONCLUSIVE"]),
}


BY3 = 1 - 0.05 / 3   # proposed: bystander tests Bonferroni over {quality, cost, checks}
for base, extra in (("inert_hh", {}), ("inert_hh_icc30", {}), ("posbias_inert_hh", {}),
                    ("heavy_ties_inert_hh", {}), ("help_S0.7", {}), ("help_S0.9", {}),
                    ("tradeoff", {})):
    VERDICT_SCENARIOS["fix_by3_" + base] = dict(VERDICT_SCENARIOS[base], by_level=BY3,
                                                expect="proposed fix: bystander at 1-0.05/3")
for base in ("inert_hh", "help_S0.7", "harm_S0.3", "objective_only"):
    VERDICT_SCENARIOS["fix_all3_" + base] = dict(VERDICT_SCENARIOS[base], by_level=BY3, trig_level=BY3,
                                                 expect="proposed alt: both sets at 1-0.05/3")
for m in (0.15, 0.20):
    for base in ("inert_absorbed", "inert_ata", "objective_only"):
        VERDICT_SCENARIOS[f"fix_chk{m:.2f}_{base}"] = dict(
            VERDICT_SCENARIOS[base], checks_margin=m, by_level=BY3,
            expect=f"proposed fix: checks_margin {m}, bystander 1-0.05/3")


def _trig_params(spec):
    t = spec["trig"]
    if t == "POSBIAS_HELP":
        ref = G.SetParams(n_tasks=HH_TASKS, S=0.7, sigma_u=SU_ICC10)
        return G.SetParams(n_tasks=HH_TASKS, sigma_u=SU_ICC10, beta=0.5, eta=ref.resolved_eta())
    return G.SetParams(**t)


def true_S_of(p: G.SetParams) -> float:
    eta = p.resolved_eta()
    return G.true_S(eta, math.sqrt(p.sigma_u ** 2 + p.sigma_e ** 2), p.tie_c, p.sigma_j, p.beta)


def _plan(cand, by):
    return {"item": "sim", "candidate": cand, "with_variant": "V1", "without_variant": "V0",
            "applies_to_all": cand == "applies_to_all",
            "trigger_tasks": None, "bystander_tasks": None}


def run_verdict(args):
    name, rep, boot = args
    spec = VERDICT_SCENARIOS[name]
    rng = random.Random(f"{name}:{rep}")
    tp = _trig_params(spec)
    r1, j1 = G.gen_set(tp, rng, "tr")
    runs, judg = r1, j1
    plan = _plan(spec["cand"], spec["by"])
    plan["trigger_tasks"] = [f"tr-t{i}" for i in range(tp.n_tasks)]
    plan["bystander_tasks"] = []
    if spec["by"] is not None:
        bp = G.SetParams(**spec["by"])
        r2, j2 = G.gen_set(bp, rng, "by")
        runs, judg = r1 + r2, j1 + j2
        plan["bystander_tasks"] = [f"by-t{i}" for i in range(bp.n_tasks)]
    prereg = dict(PREREG, seed=f"{PREREG['seed']}:{name}:{rep}")
    if "checks_margin" in spec:
        prereg["confirm"] = dict(PREREG["confirm"], checks_margin=spec["checks_margin"])
    rec = A.analyze_item(plan, runs, judg, prereg, B=boot, metrics=PRIMARY_ONLY,
                         bystander_test_level=spec.get("by_level"),
                         trigger_test_level=spec.get("trig_level"))
    t = rec["trigger"]
    out = {"verdict": rec["verdict"], "tq": t["quality"], "tres": t["result"],
           "tobj": t["objective_summary"],
           "tcost": t["objective"]["cost"]["label"], "tchk": t["objective"]["checks_passed"]["label"],
           "bdir": rec["bystander"]["direction"], "S": t["S"], "ci95": t["ci95"],
           "absorbed_max_S": rec["absorbed_max_S"], "drop_gap": rec["drop_gap"],
           "tie_rate": None}
    if spec["by"] is not None:
        b = rec["bystander"]
        out.update(bq=b["quality"], bcost=b["objective"]["cost"]["label"],
                   bchk=b["objective"]["checks_passed"]["label"])
    return name, out


# ----------------------------------------------------------------- interim

INTERIM_SCENARIOS = {
    "interim_inert": S(n_tasks=HH_TASKS),
    "interim_inert_icc30": S(n_tasks=HH_TASKS, sigma_u=SU_ICC30),
    "interim_help_S0.7": S(n_tasks=HH_TASKS, S=0.7, sigma_u=SU_ICC10),
}


def run_interim(args):
    name, rep, boot = args
    p = G.SetParams(**INTERIM_SCENARIOS[name])
    rng = random.Random(f"{name}:{rep}")
    runs, judg = G.gen_set(p, rng, "tr")
    k = math.ceil(p.n_tasks * PREREG["confirm"]["interim_look"])
    prereg = dict(PREREG, seed=f"{PREREG['seed']}:{name}:{rep}")
    plan = {"item": "sim", "with_variant": "V1", "without_variant": "V0",
            "trigger_tasks": [f"tr-t{i}" for i in range(k)]}
    im = A.interim_look(plan, runs, judg, prereg, B=boot)
    plan["trigger_tasks"] = [f"tr-t{i}" for i in range(p.n_tasks)]
    tb = A.build_pairs(runs, judg, "V1", "V0", plan["trigger_tasks"], PRIMARY_ONLY)
    fin = A.analyze_set(tb["pairs"], prereg, PREREG["confirm"]["delta_trigger"],
                        random.Random(f"{name}:{rep}:final"), boot, PRIMARY_ONLY)
    q_noint = fin["quality"]
    q_with = im["label"] if im["stop"] else q_noint
    return name, {"stop": im["stop"], "interim_label": im["label"], "q_final_nointerim": q_noint,
                  "q_with_interim": q_with, "icc_trigger": im["icc_trigger"],
                  "planned_after": im["planned_after_interim"]["trigger"]}


# ----------------------------------------------------------------- coverage

COVERAGE = {f"cov_T{T}_icc{icc}": (T, icc) for T in (10, 20, 48) for icc in (0, 30)}


def run_coverage(args):
    name, rep, boot = args
    T, icc = COVERAGE[name]
    su = SU_ICC30 if icc else 0.0
    p = G.SetParams(n_tasks=T, S=0.65, sigma_u=su, cost_effect=0.1, cost_sd_task=0.2 if icc else 0.05)
    rng = random.Random(f"{name}:{rep}")
    runs, judg = G.gen_set(p, rng, "tr")
    pairs = A.build_pairs(runs, judg, "V1", "V0", None, {"cost": A.METRICS["cost"]})["pairs"]
    bt = A.cluster_bootstrap(pairs, ["cost"], boot, random.Random(f"{name}:{rep}:b"))
    trueS = true_S_of(p)
    def cov(ci, v):
        return ci[0] <= v <= ci[1]
    return name, {"S95": cov(bt["S"]["ci95"], trueS), "S90": cov(bt["S"]["ci90"], trueS),
                  "C95": cov(bt["cost"]["ci95"], 0.1), "C90": cov(bt["cost"]["ci90"], 0.1),
                  "trueS": trueS}


# ----------------------------------------------------------------- factorial

def fact_truth(k):
    eff = [0.0] * k                  # on-minus-off main effects
    eff[3], eff[4], eff[5] = 1.0, -0.8, 0.4
    return eff


FACTORIAL = {"fact_H16_k12_nofold": (12, False), "fact_H16_k12_fold": (12, True),
             "fact_H32_k24_nofold": (24, False), "fact_H32_k24_fold": (24, True),
             "fact_H16_k12_nofold_shuffled": (12, "shuffled"),
             "fact_H32_k24_nofold_shuffled": (24, "shuffled")}


def _design(k, fold, seed):
    """True: foldover. False: Sylvester column order without foldover (the old rule, kept to
    show aliasing). "shuffled": no foldover, columns shuffled with the seed (the fallback rule)."""
    if fold is True:
        return A.build_design(k, True)
    if fold == "shuffled":
        return A.build_design(k, False, seed)
    d = A.build_design(k, True)
    n = len(d["rows"]) // 2
    return {"name": d["name"], "k": k, "foldover": False, "rows": d["rows"][:n]}


def run_factorial(args):
    name, rep, boot = args
    k, fold = FACTORIAL[name]
    des = _design(k, fold, f"{PREREG['seed']}:{name}:{rep}")
    eff = fact_truth(k)
    c_red = 1.5                      # factors 1 and 2 redundant: +1.5 if either is on
    rng = random.Random(f"{name}:{rep}")
    scores = {}
    for t in range(48):
        u = rng.gauss(0, 1.5)
        sc = []
        for row in des["rows"]:
            v = 5 + u + sum(eff[j] / 2 * row[j] for j in range(k))
            v += c_red * (1 if (row[0] == 1 or row[1] == 1) else 0) - 0.75 * c_red
            v += rng.gauss(0, 1.5)
            sc.append(min(10, max(0, round(v))))
        scores[f"t{t}"] = sc
    res = A.factorial_effects(des, scores, boot, random.Random(f"{name}:{rep}:b"), q=PREREG["screen"]["bh_q"])
    truth = list(eff)
    truth[0] = truth[1] = c_red / 2
    out = []
    for f in res:
        j = f["factor"] - 1
        out.append({"est": f["est"], "excl0": f["ci95"][0] > 0 or f["ci95"][1] < 0,
                    "sign_ok": (f["est"] > 0) == (truth[j] > 0), "flag": f["bh_flag"]})
    return name, {"factors": out, "truth": truth}


# ----------------------------------------------------------------- driver

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--reps", type=int, default=500)
    ap.add_argument("--fact-reps", type=int, default=200)
    ap.add_argument("--boot", type=int, default=BOOT)
    ap.add_argument("--fact-boot", type=int, default=2000)
    ap.add_argument("--only", default="")
    ap.add_argument("--workers", type=int, default=os.cpu_count())
    ap.add_argument("--out", default="results.json", help="file name next to this script")
    a = ap.parse_args()
    only = set(filter(None, a.only.split(",")))
    jobs = []
    for group, fn, names, reps, boot in (
            ("verdict", run_verdict, VERDICT_SCENARIOS, a.reps, a.boot),
            ("interim", run_interim, INTERIM_SCENARIOS, a.reps, a.boot),
            ("coverage", run_coverage, COVERAGE, a.reps, a.boot),
            ("factorial", run_factorial, FACTORIAL, a.fact_reps, a.fact_boot)):
        for n in names:
            if only and n not in only and group not in only:
                continue
            jobs += [(fn, (n, r, boot)) for r in range(reps)]
    t0 = time.time()
    results: dict[str, list] = {}
    with Pool(a.workers) as pool:
        for name, out in pool.imap_unordered(_call, jobs, chunksize=4):
            results.setdefault(name, []).append(out)
    path = os.path.join(HERE, a.out)
    old = {}
    if only and os.path.exists(path):
        with open(path) as fh:
            old = json.load(fh)
    old.update(results)
    with open(path, "w") as fh:
        json.dump(old, fh)
    print(f"{len(jobs)} jobs in {time.time() - t0:.0f}s")


def _call(job):
    fn, args = job
    return fn(args)


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Statistics for the setup audit (references/06-statistics.md). Standard library only.

Subcommands:
  sample-sizes                      print the three sample-size tables
  design  --k K [--no-foldover --seed S]   build and verify a Sylvester-Hadamard screen design
  item    --prereg --runs --judgments --plan [--interim]   P9 verdict for one item
  aa      --prereg --runs --judgments --plan               T5 noise-floor numbers
  grader-validation --prereg --records                     PF grader validation (GF1)
  fidelity --prereg --grades --plan [--out]                PF adherence rates and comparisons
"""
from __future__ import annotations

import argparse
import json
import math
import random
import sys
from statistics import NormalDist

Z = NormalDist().inv_cdf

# --------------------------------------------------------------------------- prereg

def _scalar(tok: str):
    tok = tok.strip()
    if tok == "" or tok in ("null", "~"):
        return None
    if tok in ("true", "false"):
        return tok == "true"
    if tok == "{}":
        return {}
    if tok == "[]":
        return []
    if tok.startswith("[") and tok.endswith("]"):
        return [_scalar(p) for p in tok[1:-1].split(",") if p.strip()]
    if tok.startswith("{") and tok.endswith("}"):
        out = {}
        for part in tok[1:-1].split(","):
            if part.strip():
                k, v = part.split(":", 1)
                out[k.strip().strip("\"'")] = _scalar(v)
        return out
    if len(tok) >= 2 and tok[0] == tok[-1] and tok[0] in "\"'":
        return tok[1:-1]
    try:
        return int(tok)
    except ValueError:
        pass
    try:
        return float(tok)
    except ValueError:
        return tok


def _strip_comment(line: str) -> str:
    quote = None
    for i, ch in enumerate(line):
        if ch in "\"'":
            quote = None if quote == ch else (ch if quote is None else quote)
        elif ch == "#" and quote is None and (i == 0 or line[i - 1] in " \t"):
            return line[:i]
    return line


def parse_prereg_text(text: str) -> dict:
    """Parse the block-mapping subset of YAML used by templates/preregistration.yaml."""
    root: dict = {}
    stack: list[tuple[int, dict]] = [(-1, root)]
    for raw in text.splitlines():
        line = _strip_comment(raw).rstrip()
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip(" "))
        if line.strip().startswith("- ") or line.strip() == "-":
            raise ValueError(f"block lists are not supported; write lists inline as [a, b]: {raw!r}")
        key, sep, val = line.strip().partition(":")
        if not sep:
            raise ValueError(f"unsupported prereg line: {raw!r}")
        while stack[-1][0] >= indent:
            stack.pop()
        parent = stack[-1][1]
        key = key.strip().strip("\"'")
        if val.strip() == "":
            child: dict = {}
            parent[key] = child
            stack.append((indent, child))
        else:
            parent[key] = _scalar(val)
    return root


def load_prereg(path: str) -> dict:
    with open(path, encoding="utf-8") as fh:
        return parse_prereg_text(fh.read())


# The audit config and state templates use the same YAML subset; gatecheck.py reads them with this.
load_yaml = load_prereg


# --------------------------------------------------------------------------- sample sizes

def n_help(S: float, alpha: float = 0.05, power: float = 0.8) -> int:
    za, zb = Z(1 - alpha / 2), Z(power)
    return math.ceil(((za * 0.5 + zb * math.sqrt(S * (1 - S))) / (S - 0.5)) ** 2)


def n_equivalence(delta: float, alpha: float = 0.05, power: float = 0.8) -> int:
    za, zb = Z(1 - alpha), Z(1 - (1 - power) / 2)
    return math.ceil((za + zb) ** 2 * 0.25 / delta ** 2)


def n_noninferiority(delta: float, alpha: float = 0.025, power: float = 0.8) -> int:
    za, zb = Z(1 - alpha), Z(power)
    return math.ceil((za + zb) ** 2 * 0.25 / delta ** 2)


def design_effect(m: float, icc: float) -> float:
    return 1 + (m - 1) * icc


def planned_pairs(candidate: str, prereg: dict, icc: float | None = None) -> dict:
    """icc None -> confirm.planning_icc. T5's A/A ICC is ~0 by construction and is never used."""
    c = prereg["confirm"]
    if icc is None:
        icc = c["planning_icc"]
    m = c["max_reps_per_task"]
    deff = design_effect(m, icc)
    if candidate == "help/hurt":
        base = n_help(c["target_S"], alpha=1 - c["decision_level"])
    elif candidate == "absorbed":
        base = n_equivalence(c["delta_trigger"])
    elif candidate == "applies_to_all":
        base = n_equivalence(c["delta_bystander"])
    else:
        raise ValueError(candidate)
    trig = min(math.ceil(base * deff), c["max_pairs_per_set"])
    out = {"trigger": trig, "trigger_tasks": math.ceil(trig / m), "design_effect": deff, "icc": icc}
    if candidate == "applies_to_all":
        out["bystander"] = 0
    else:
        by = min(c["confirm_bystander_tasks"] * m, c["max_pairs_per_set"])
        out["bystander"] = by
    return out


# --------------------------------------------------------------------------- pairs

PRIMARY = ("cost", "checks_passed")
# name -> (kind, better side): "log" = ln(with/without), "diff" = with - without
METRICS = {
    "cost": ("log", "lower"),
    "checks_passed": ("diff", "higher"),
    "duration": ("log", "lower"),
    "output_tokens": ("log", "lower"),
    "tool_calls": ("diff", "lower"),
    "tool_errors": ("diff", "lower"),
    "simulator_replies": ("diff", "lower"),
}


def _raw_metric(run: dict, name: str):
    if name == "cost":
        return run.get("priced_cost_usd")
    if name == "checks_passed":
        v = run.get("checks_passed")
        return None if v is None else (1.0 if v else 0.0)
    if name == "duration":
        return run.get("duration_ms")
    if name == "output_tokens":
        return (run.get("usage") or {}).get("output")
    return run.get(name)


def metric_delta(run_with: dict, run_without: dict, name: str):
    kind, _ = METRICS[name]
    a, b = _raw_metric(run_with, name), _raw_metric(run_without, name)
    if a is None or b is None:
        return None
    if kind == "log":
        if a <= 0 or b <= 0:
            return None
        return math.log(a / b)
    return a - b


def combine_orders(judgments: list[dict], run_with: str) -> float:
    """Two-order combination (05-judge.md). Returns the score for *with*: 1, 0 or 0.5.
    A missing or errored call counts as a tie for that order."""
    calls = []
    for j in judgments:
        w = j.get("winner")
        if j.get("error") or w not in ("A", "B"):
            calls.append("tie")
            continue
        winner_run = j["order"][0] if w == "A" else j["order"][1]
        calls.append("with" if winner_run == run_with else "without")
    while len(calls) < 2:
        calls.append("tie")
    if calls[0] == calls[1] == "with":
        return 1.0
    if calls[0] == calls[1] == "without":
        return 0.0
    return 0.5


def build_pairs(runs: list[dict], judgments: list[dict], with_variant: str,
                without_variant: str, task_ids=None, metrics=METRICS) -> dict:
    """Assemble scored pairs. A pair's arm uses its last non-harness_error run (the re-run);
    an arm with none is a dropped pair counted against that arm."""
    task_ids = None if task_ids is None else set(task_ids)
    by_pair: dict[str, dict] = {}
    for r in runs:
        if task_ids is not None and r["task_id"] not in task_ids:
            continue
        if r["variant_id"] == with_variant:
            arm = "with"
        elif r["variant_id"] == without_variant:
            arm = "without"
        else:
            continue
        p = by_pair.setdefault(r["pair_id"], {"task_id": r["task_id"], "with": [], "without": []})
        p[arm].append(r)
    jidx: dict[frozenset, list] = {}
    for j in judgments:
        if j.get("kind", "pairwise") != "pairwise":
            continue
        jidx.setdefault(frozenset(j["runs"]), []).append(j)
    pairs, drops = [], {"with": 0, "without": 0}
    missing_judgments = 0
    for pid, p in by_pair.items():
        usable = {}
        for arm in ("with", "without"):
            ok = [r for r in p[arm] if r.get("outcome") != "harness_error"]
            usable[arm] = ok[-1] if ok else None
        if usable["with"] is None or usable["without"] is None:
            for arm in ("with", "without"):
                if usable[arm] is None:
                    drops[arm] += 1
            continue
        rw, ro = usable["with"], usable["without"]
        js = jidx.get(frozenset((rw["run_id"], ro["run_id"])), [])
        if len(js) < 2:
            missing_judgments += 1
        pair = {"pair_id": pid, "task_id": p["task_id"], "score": combine_orders(js[:2], rw["run_id"])}
        for m in metrics:
            pair[m] = metric_delta(rw, ro, m)
        pairs.append(pair)
    return {"pairs": pairs, "planned": len(by_pair), "dropped": drops,
            "missing_judgments": missing_judgments}


# --------------------------------------------------------------------------- bootstrap

def _percentile(sorted_vals: list[float], level: float) -> list[float]:
    """Percentile interval: order statistics floor(B*a/2) and ceil(B*(1-a/2))-1."""
    B = len(sorted_vals)
    a = 1 - level
    lo = sorted_vals[max(0, math.floor(B * a / 2))]
    hi = sorted_vals[min(B - 1, math.ceil(B * (1 - a / 2)) - 1)]
    return [lo, hi]


def cluster_bootstrap(pairs: list[dict], metrics, B: int, rng: random.Random,
                      levels=(0.95, 0.90)) -> dict:
    """Resample tasks with replacement. S is the pair-weighted mean of scores; each objective
    metric is the mean over tasks of the per-task mean delta (06 §Objective metrics)."""
    tasks: dict[str, list[dict]] = {}
    for p in pairs:
        tasks.setdefault(p["task_id"], []).append(p)
    keys = sorted(tasks)
    T = len(keys)
    s_sum = [sum(p["score"] for p in tasks[k]) for k in keys]
    s_n = [len(tasks[k]) for k in keys]
    tmeans = {}
    for m in metrics:
        col = []
        for k in keys:
            vals = [p[m] for p in tasks[k] if p.get(m) is not None]
            col.append(sum(vals) / len(vals) if vals else None)
        tmeans[m] = col
    out = {"tasks": T, "pairs": sum(s_n)}
    if T == 0:
        out["S"] = {"est": None}
        for m in metrics:
            out[m] = {"est": None}
        return out
    est = {"S": sum(s_sum) / sum(s_n)}
    for m in metrics:
        vals = [v for v in tmeans[m] if v is not None]
        est[m] = sum(vals) / len(vals) if vals else None
    boots = {"S": []}
    for m in metrics:
        boots[m] = []
    rng_choices = rng.choices
    idx_range = range(T)
    mlist = [(m, tmeans[m]) for m in metrics if est[m] is not None]
    for _ in range(B):
        idx = rng_choices(idx_range, k=T)
        ss = sn = 0
        for i in idx:
            ss += s_sum[i]
            sn += s_n[i]
        boots["S"].append(ss / sn)
        for m, col in mlist:
            tot = c = 0
            for i in idx:
                v = col[i]
                if v is not None:
                    tot += v
                    c += 1
            if c:
                boots[m].append(tot / c)
    for name in ["S"] + [m for m, _ in mlist]:
        sv = sorted(boots[name])
        d = {"est": est[name]}
        for lv in levels:
            d["ci%g" % (lv * 100) if lv < 0.999 else "ci99.9"] = _percentile(sv, lv)
        out[name] = d
    for m in metrics:
        if est[m] is None:
            out[m] = {"est": None}
    return out


# --------------------------------------------------------------------------- labels

def quality_label(sd: dict, n_tasks: int, delta: float, min_tasks: int,
                  test_key: str = "ci_decision") -> str:
    if n_tasks < min_tasks or sd.get("est") is None:
        return "Q?"
    lo95, hi95 = sd[test_key]
    lo90, hi90 = sd["ci90"]
    if lo95 > 0.5:
        return "Q+"
    if hi95 < 0.5:
        return "Q-"
    if lo90 >= 0.5 - delta and hi90 <= 0.5 + delta:
        return "Q="
    return "Q?"


def metric_label(md: dict, better: str, margin, n_tasks: int, min_tasks: int,
                 test_key: str = "ci_decision") -> str:
    """better: 'lower' or 'higher'. margin None -> no equivalence possible, sign-only."""
    if n_tasks < min_tasks or md.get("est") is None:
        return "unclear"
    est = md["est"]
    lo95, hi95 = md[test_key]
    lo90, hi90 = md["ci90"]
    mg = 0.0 if margin is None else margin
    g = 1 if better == "higher" else -1
    if g == 1:
        is_better = lo95 > 0 and est > mg
        is_worse = hi95 < 0 and est < -mg
    else:
        is_better = hi95 < 0 and est < -mg
        is_worse = lo95 > 0 and est > mg
    if is_better:
        return "better"
    if is_worse:
        return "worse"
    if margin is not None and lo90 >= -margin and hi90 <= margin:
        return "equivalent"
    return "unclear"


def objective_summary(labels: dict) -> str:
    vals = [labels[m] for m in PRIMARY]
    b, w = "better" in vals, "worse" in vals
    if b and w:
        return "mixed"
    if b:
        return "better"
    if w:
        return "worse"
    if all(v == "equivalent" for v in vals):
        return "equivalent"
    return "unclear"


def trigger_result(q: str, obj: str, quality_floor_ok: bool = False) -> str:
    """quality_floor_ok: the set has >= min_tasks_per_set tasks and the 95% lower bound of S
    is >= 0.5 - delta. Then Q? with an objective improvement is `better` (06 §Result)."""
    if q == "Q+":
        return "mixed" if obj in ("worse", "mixed") else "better"
    if q == "Q-":
        return "mixed" if obj in ("better", "mixed") else "worse"
    if q == "Q=":
        return {"better": "better", "worse": "worse", "equivalent": "equivalent"}.get(obj, "inconclusive")
    if q == "Q?" and quality_floor_ok and obj == "better":
        return "better"
    return "inconclusive"


def bystander_direction(q: str, labels: dict) -> str:
    good = q == "Q+" or any(labels[m] == "better" for m in PRIMARY)
    bad = q == "Q-" or any(labels[m] == "worse" for m in PRIMARY)
    if good and bad:
        return "mixed"
    if good:
        return "better"
    if bad:
        return "worse"
    return "not worse"


VERDICT = {
    "better":       {"better": "KEEP", "not worse": "KEEP", "worse": "TRADEOFF", "mixed": "TRADEOFF"},
    "equivalent":   {"better": "KEEP", "not worse": "ABSORBED", "worse": "HARMFUL", "mixed": "TRADEOFF"},
    "inconclusive": {"better": "KEEP", "not worse": "INCONCLUSIVE", "worse": "HARMFUL*", "mixed": "TRADEOFF"},
    "worse":        {"better": "TRADEOFF", "not worse": "HARMFUL", "worse": "HARMFUL", "mixed": "HARMFUL"},
    "mixed":        {"better": "TRADEOFF", "not worse": "TRADEOFF", "worse": "HARMFUL", "mixed": "TRADEOFF"},
}


def margins(prereg: dict) -> dict:
    c = prereg["confirm"]
    cm = c.get("count_margins") or {}
    return {"cost": c["objective_margin"], "duration": c["objective_margin"],
            "output_tokens": c["objective_margin"], "checks_passed": c["checks_margin"],
            "tool_calls": cm.get("tool_calls"), "tool_errors": cm.get("tool_errors"),
            "simulator_replies": cm.get("simulator_replies")}


def _ci_key(level: float) -> str:
    return "ci99.9" if level >= 0.999 else "ci%g" % (level * 100)


def analyze_set(pairs: list[dict], prereg: dict, delta: float, rng: random.Random,
                B: int, metrics=METRICS, levels=(0.95, 0.90), test_level: float | None = None) -> dict:
    """test_level: interval for Q+/Q-/better/worse; None -> confirm.decision_level (1 - 0.05/3).
    Other values exist only so validation/stats can compare rules."""
    c = prereg["confirm"]
    if test_level is None:
        test_level = c["decision_level"]
    levels = tuple(levels) + (test_level,)
    src_key = _ci_key(test_level)
    boot = cluster_bootstrap(pairs, list(metrics), B, rng, levels)
    for name in ["S"] + list(metrics):
        if src_key in boot.get(name, {}):
            boot[name]["ci_decision"] = boot[name][src_key]
    test_key = "ci_decision"
    T = boot["tasks"]
    q = quality_label(boot["S"], T, delta, c["min_tasks_per_set"], test_key)
    mg = margins(prereg)
    objective, secondary, labels = {}, {}, {}
    for m in metrics:
        lab = metric_label(boot[m], METRICS[m][1], mg[m], T, c["min_tasks_per_set"], test_key)
        labels[m] = lab
        entry = dict(boot[m], label=lab)
        (objective if m in PRIMARY else secondary)[m] = entry
    out = {"pairs": boot["pairs"], "tasks": T, "S": boot["S"].get("est"),
           "ci95": boot["S"].get("ci95"), "ci90": boot["S"].get("ci90"),
           "ci_decision": boot["S"].get("ci_decision"), "decision_level": test_level,
           "quality": q, "objective": objective, "secondary": secondary,
           "objective_summary": objective_summary(labels)}
    if "ci99.9" in boot["S"]:
        out["ci99.9"] = boot["S"]["ci99.9"]
    return out


def _rng(prereg: dict, *parts) -> random.Random:
    return random.Random(":".join([str(prereg["seed"])] + [str(p) for p in parts]))


def by_provenance(pairs: list[dict], provenance: dict) -> dict:
    """Point estimates per task provenance (real | handpicked | synthetic), descriptive only."""
    out: dict[str, dict] = {}
    for p in pairs:
        prov = provenance.get(p["task_id"], "unknown")
        d = out.setdefault(prov, {"pairs": 0, "tasks": set(), "score_sum": 0.0})
        d["pairs"] += 1
        d["tasks"].add(p["task_id"])
        d["score_sum"] += p["score"]
    return {k: {"pairs": v["pairs"], "tasks": len(v["tasks"]), "S": v["score_sum"] / v["pairs"]}
            for k, v in sorted(out.items())}


def analyze_item(plan: dict, runs: list[dict], judgments: list[dict], prereg: dict,
                 B: int = 10000, metrics=METRICS, exclude_tasks=frozenset(),
                 bystander_test_level: float | None = None,
                 trigger_test_level: float | None = None, _sensitivity: bool = True) -> dict:
    """plan: {item, candidate, with_variant, without_variant, trigger_tasks, bystander_tasks,
    applies_to_all, planned_pairs?, validity?: {t5_pooled, t5_strata, judge_calibration},
    transcript_only_tasks?, provenance?: {task_id: real | handpicked | synthetic}}"""
    c = prereg["confirm"]
    ata = bool(plan.get("applies_to_all")) or plan.get("candidate") == "applies_to_all"
    d_trig = c["delta_bystander"] if ata else c["delta_trigger"]
    trig_ids = [t for t in plan["trigger_tasks"] if t not in exclude_tasks]
    tb = build_pairs(runs, judgments, plan["with_variant"], plan["without_variant"], trig_ids, metrics)
    trig = analyze_set(tb["pairs"], prereg, d_trig, _rng(prereg, plan["item"], "trigger"), B, metrics,
                       test_level=trigger_test_level)
    trig["dropped"] = tb["dropped"]
    floor_ok = (trig["tasks"] >= c["min_tasks_per_set"] and trig["ci95"] is not None
                and trig["ci95"][0] >= 0.5 - d_trig)
    trig["result"] = trigger_result(trig["quality"], trig["objective_summary"], floor_ok)
    provenance = plan.get("provenance") or {}
    if provenance:
        trig["by_provenance"] = by_provenance(tb["pairs"], provenance)
    planned = tb["planned"]
    drops = dict(tb["dropped"])
    if ata:
        bys = {"direction": "not worse", "note": "applies_to_all: trigger set is the bystander sample"}
    else:
        by_ids = [t for t in plan["bystander_tasks"] if t not in exclude_tasks]
        bb = build_pairs(runs, judgments, plan["with_variant"], plan["without_variant"], by_ids, metrics)
        bys = analyze_set(bb["pairs"], prereg, c["delta_bystander"],
                          _rng(prereg, plan["item"], "bystander"), B, metrics,
                          test_level=bystander_test_level)
        bys["dropped"] = bb["dropped"]
        if provenance:
            bys["by_provenance"] = by_provenance(bb["pairs"], provenance)
        bys["direction"] = bystander_direction(bys["quality"],
                                               {m: bys["objective"][m]["label"] for m in PRIMARY})
        planned += bb["planned"]
        for k in drops:
            drops[k] += bb["dropped"][k]
    raw = VERDICT[trig["result"]][bys["direction"]]
    notes = []
    verdict = raw.rstrip("*")
    if raw == "HARMFUL*":
        notes.append("costs elsewhere; no evidence it helps where it applies")
    gap = abs(drops["with"] - drops["without"]) / planned if planned else 0.0
    if gap > c["max_drop_gap"]:
        verdict = "INCONCLUSIVE"
        notes.append(f"drop-gap {gap:.3f} > {c['max_drop_gap']}")
    validity = plan.get("validity") or {}
    invalid = [k for k, v in validity.items() if v is False]
    if invalid:
        notes.append("invalid: " + ", ".join(sorted(invalid)))
    rec = {"item": plan["item"], "verdict": verdict, "prereg_version": prereg.get("version"),
           "judge_model_id": (prereg.get("models") or {}).get("judge"),
           "agent_model_id": plan.get("agent_model_id"),
           "candidate": "applies_to_all" if ata else plan.get("candidate"),
           "planned_pairs": plan.get("planned_pairs"), "trigger": trig, "bystander": bys,
           "drop_gap": gap, "valid": not invalid,
           "absorbed_max_S": trig["ci90"][1] if verdict == "ABSORBED" else None,
           "leans_helpful": leans_helpful(verdict, trig, c),
           "changes_without_transcript_only": None, "notes": "; ".join(notes)}
    if not _sensitivity:
        return rec
    tonly = set(plan.get("transcript_only_tasks") or [])
    if tonly:
        alt = analyze_item(plan, runs, judgments, prereg, B, metrics, frozenset(tonly),
                           bystander_test_level, trigger_test_level, _sensitivity=False)
        rec["changes_without_transcript_only"] = alt["verdict"] != verdict
        rec["verdict_without_transcript_only"] = alt["verdict"]
    synth = {t for t, prov in provenance.items() if prov == "synthetic"}
    rec["changes_without_synthetic"] = None
    if synth:
        alt = analyze_item(plan, runs, judgments, prereg, B, metrics, frozenset(synth),
                           bystander_test_level, trigger_test_level, _sensitivity=False)
        rec["changes_without_synthetic"] = alt["verdict"] != verdict
        rec["verdict_without_synthetic"] = alt["verdict"]
    return rec


def leans_helpful(verdict: str, trig: dict, confirm: dict) -> bool:
    """ABSORBED items that may still help (06-statistics.md §Verdict): trigger S at least
    confirm.leans_helpful_S, or trigger ci90 upper bound at least confirm.leans_helpful_upper.
    Such an item is never deleted in a batch approval."""
    if verdict != "ABSORBED":
        return False
    S = trig.get("S")
    ci90 = trig.get("ci90")
    return bool((S is not None and S >= confirm["leans_helpful_S"])
                or (ci90 is not None and ci90[1] >= confirm["leans_helpful_upper"]))


def interim_look(plan: dict, runs: list[dict], judgments: list[dict], prereg: dict,
                 B: int = 10000) -> dict:
    """Haybittle-Peto interim on the trigger set: stop only if the 99.9% interval gives Q+/Q-.
    Also re-estimates the ICC from the item's own trigger pairs; if it is above
    confirm.planning_icc, planned_after_interim is the larger n (within max_pairs_per_set)."""
    tb = build_pairs(runs, judgments, plan["with_variant"], plan["without_variant"],
                     plan["trigger_tasks"], {})
    boot = cluster_bootstrap(tb["pairs"], [], B, _rng(prereg, plan["item"], "interim"),
                             levels=(0.999,))
    T = boot["tasks"]
    res = {"tasks": T, "pairs": boot["pairs"], "S": boot["S"].get("est"),
           "ci99.9": boot["S"].get("ci99.9"), "stop": False, "label": None}
    groups: dict[str, list[float]] = {}
    for p in tb["pairs"]:
        groups.setdefault(p["task_id"], []).append(p["score"])
    icc = icc_oneway(list(groups.values()))
    planning = prereg["confirm"]["planning_icc"]
    candidate = plan.get("candidate") or "help/hurt"
    if plan.get("applies_to_all"):
        candidate = "applies_to_all"
    res["icc_trigger"] = icc
    res["planned_after_interim"] = planned_pairs(
        candidate, prereg, max(planning, icc) if icc is not None else planning)
    if T >= prereg["confirm"]["min_tasks_per_set"] and res["ci99.9"]:
        lo, hi = res["ci99.9"]
        if lo > 0.5:
            res.update(stop=True, label="Q+")
        elif hi < 0.5:
            res.update(stop=True, label="Q-")
    return res


# --------------------------------------------------------------------------- T5 / ICC

def icc_oneway(groups: list[list[float]]) -> float | None:
    """One-way ANOVA ICC(1) with unbalanced-group n0."""
    groups = [g for g in groups if g]
    k = len(groups)
    N = sum(len(g) for g in groups)
    if k < 2 or N <= k:
        return None
    grand = sum(sum(g) for g in groups) / N
    msb = sum(len(g) * (sum(g) / len(g) - grand) ** 2 for g in groups) / (k - 1)
    msw = sum(sum((x - sum(g) / len(g)) ** 2 for x in g) for g in groups) / (N - k)
    n0 = (N - sum(len(g) ** 2 for g in groups) / N) / (k - 1)
    denom = msb + (n0 - 1) * msw
    return None if denom <= 0 else (msb - msw) / denom


def stderr_metric_sd(pairs: list[dict], metric: str) -> float | None:
    tasks: dict[str, list[float]] = {}
    for p in pairs:
        if p.get(metric) is not None:
            tasks.setdefault(p["task_id"], []).append(p[metric])
    means = [sum(v) / len(v) for v in tasks.values()]
    if len(means) < 2:
        return None
    mu = sum(means) / len(means)
    return math.sqrt(sum((x - mu) ** 2 for x in means) / (len(means) - 1))


# --------------------------------------------------------------------------- P8 screen

def hadamard(n: int) -> list[list[int]]:
    if n < 1 or n & (n - 1):
        raise ValueError("Sylvester construction needs a power of two")
    H = [[1]]
    while len(H) < n:
        H = [row + row for row in H] + [row + [-x for x in row] for row in H]
    return H


def build_design(k: int, foldover: bool = True, seed=None) -> dict:
    """Factor j goes to column j, or, without foldover, to a column order shuffled with the
    prereg seed so that likely-redundant neighbours do not land on alias triples
    (col i x col j = col (i XOR j)). Without foldover a seed is required."""
    if not foldover and seed is None:
        raise ValueError("without foldover, pass the prereg seed to shuffle column assignment")
    if k < 1:
        raise ValueError("a screen needs at least one factor")
    if k > 31:
        raise ValueError("k > 31: group factors further (06-statistics.md)")
    n = 4
    while n < k + 1:  # smallest Sylvester H_n with n - 1 >= k columns, from H4: H4 for k <= 3, H8 for k <= 7, ...
        n *= 2
    name = f"H{n}"
    H = hadamard(n)
    cols = list(range(1, n))
    if not foldover:
        random.Random(f"{seed}:design").shuffle(cols)
    cols = cols[:k]
    rows = [[r[c] for c in cols] for r in H]
    if foldover:
        rows = rows + [[-x for x in r] for r in rows]
    return {"name": name, "k": k, "foldover": foldover, "columns": cols, "rows": rows}


def check_design(design: dict) -> tuple[bool, str]:
    rows, k = design["rows"], design["k"]
    lines = [f"design {design['name']} k={k} foldover={design['foldover']} runs/task={len(rows)}"]
    if "columns" in design:
        lines.append("factor -> Hadamard column: " + ", ".join(
            f"{j + 1}->{c}" for j, c in enumerate(design["columns"])))
    ok = True
    for j in range(k):
        s = sum(r[j] for r in rows)
        if s != 0:
            ok = False
            lines.append(f"FAIL column {j + 1} sum {s}")
    for a in range(k):
        for b in range(a + 1, k):
            d = sum(r[a] * r[b] for r in rows)
            if d != 0:
                ok = False
                lines.append(f"FAIL columns {a + 1},{b + 1} dot {d}")
    aliases = []
    for a in range(k):
        for b in range(a + 1, k):
            prod = [r[a] * r[b] for r in rows]
            for c in range(k):
                if c in (a, b):
                    continue
                col = [r[c] for r in rows]
                d = sum(x * y for x, y in zip(prod, col))
                if abs(d) == len(rows):
                    aliases.append(f"factor {c + 1} = {'+' if d > 0 else '-'}factor {a + 1} x factor {b + 1}")
    lines.append(f"column sums 0 and pairwise orthogonal: {'PASS' if ok else 'FAIL'}")
    lines.append(f"main effects fully aliased with two-factor interactions: {len(aliases)}")
    lines.extend("  " + a for a in aliases)
    return ok, "\n".join(lines) + "\n"


def sign_test_p(effects: list[float]) -> float:
    nz = [e for e in effects if e != 0]
    n = len(nz)
    if n == 0:
        return 1.0
    k = sum(1 for e in nz if e > 0)
    def cdf(x):
        return sum(math.comb(n, i) for i in range(0, x + 1)) / 2 ** n
    p = 2 * min(cdf(k), 1 - cdf(k - 1))
    return min(1.0, p)


def bh(pvals: list[float], q: float) -> list[bool]:
    m = len(pvals)
    order = sorted(range(m), key=lambda i: pvals[i])
    kmax = 0
    for rank, i in enumerate(order, 1):
        if pvals[i] <= q * rank / m:
            kmax = rank
    flags = [False] * m
    for rank, i in enumerate(order, 1):
        if rank <= kmax:
            flags[i] = True
    return flags


def factorial_effects(design: dict, scores: dict, B: int, rng: random.Random,
                      q: float | None = None) -> list[dict]:
    """scores: {task_id: [score per design row, None if missing]}. Per task, effect =
    mean(score | on) - mean(score | off); mean over tasks with a cluster-bootstrap 95% CI."""
    rows, k = design["rows"], design["k"]
    per_factor = []
    for j in range(k):
        eff = []
        for t, sc in scores.items():
            on = [s for s, r in zip(sc, rows) if s is not None and r[j] == 1]
            off = [s for s, r in zip(sc, rows) if s is not None and r[j] == -1]
            if on and off:
                eff.append(sum(on) / len(on) - sum(off) / len(off))
        T = len(eff)
        est = sum(eff) / T if T else None
        bs = []
        for _ in range(B if T else 0):
            idx = rng.choices(range(T), k=T)
            bs.append(sum(eff[i] for i in idx) / T)
        bs.sort()
        per_factor.append({"factor": j + 1, "tasks": T, "est": est,
                           "ci95": _percentile(bs, 0.95) if bs else None,
                           "p_sign": sign_test_p(eff)})
    if q is not None:
        for f, flag in zip(per_factor, bh([f["p_sign"] for f in per_factor], q)):
            f["bh_flag"] = flag
    return per_factor


# --------------------------------------------------------------------------- P7

def trigger_status(recall: float, false_fire: float, prereg: dict) -> str:
    ts = prereg["trigger_screen"]
    if recall < ts["min_recall"]:
        return "NOT_FIRING"
    if false_fire > ts["max_false_fire"]:
        return "FALSE_FIRE"
    return "OK"


# --------------------------------------------------------------------------- PF subagent fidelity

def n_paired_mean(delta: float, sd: float, alpha: float = 0.05, power: float = 0.8) -> int:
    """Tasks needed to detect a mean paired difference `delta` with per-task SD `sd`
    (two-sided alpha). PF calls it with alpha = 1 - fidelity.decision_level."""
    return math.ceil(((Z(1 - alpha / 2) + Z(power)) * sd / delta) ** 2)


def wilson(k: int, n: int, z: float = Z(0.95)) -> tuple[float, float]:
    """Wilson score bounds for k/n; with the default z each bound is one-sided 95%."""
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))


def grader_validation(records: list[dict], prereg: dict) -> dict:
    """GF1 (11-subagent-fidelity.md). records: {family, kind: plant | clean, flagged: bool}.
    A family passes when it has enough plants and clean controls, the lower bound of its
    detection rate is >= fidelity.grader_min_detection, and the upper bound of its false-flag
    rate on clean controls is <= fidelity.grader_max_false_flag."""
    f = prereg["fidelity"]
    fams: dict[str, dict] = {}
    for r in records:
        d = fams.setdefault(r["family"], {"plants": 0, "detected": 0, "clean": 0, "false_flags": 0})
        if r["kind"] == "plant":
            d["plants"] += 1
            d["detected"] += bool(r["flagged"])
        elif r["kind"] == "clean":
            d["clean"] += 1
            d["false_flags"] += bool(r["flagged"])
        else:
            raise ValueError(r["kind"])
    out = {}
    for fam, d in sorted(fams.items()):
        lo = wilson(d["detected"], d["plants"])[0]
        hi = wilson(d["false_flags"], d["clean"])[1]
        reasons = []
        if d["plants"] < f["grader_plants_per_family"]:
            reasons.append(f"plants {d['plants']} < {f['grader_plants_per_family']}")
        if d["clean"] < f["grader_clean_controls"]:
            reasons.append(f"clean controls {d['clean']} < {f['grader_clean_controls']}")
        if lo < f["grader_min_detection"]:
            reasons.append(f"detection lower bound {lo:.3f} < {f['grader_min_detection']}")
        if hi > f["grader_max_false_flag"]:
            reasons.append(f"false-flag upper bound {hi:.3f} > {f['grader_max_false_flag']}")
        out[fam] = dict(d, detection_lower=lo, false_flag_upper=hi, passed=not reasons,
                        reasons=reasons)
    return {"families": out, "pass": bool(out) and all(v["passed"] for v in out.values())}


FID_OUTCOME = {
    "better":     {"better": "ADOPT", "equivalent": "ADOPT", "unclear": "ADOPT", "worse": "TRADEOFF"},
    "equivalent": {"better": "ADOPT", "equivalent": "NO_GAIN", "unclear": "NO_GAIN", "worse": "REJECT"},
    "worse":      {"better": "REJECT", "equivalent": "REJECT", "unclear": "REJECT", "worse": "REJECT"},
    "unclear":    {"better": "INCONCLUSIVE", "equivalent": "INCONCLUSIVE", "unclear": "INCONCLUSIVE",
                   "worse": "INCONCLUSIVE"},
}


def _fid_usable(rows: list[dict], flow: str, variant: str) -> dict:
    """(task_id, rep) -> last graded row that is not a harness_error. A row without an
    adherence value (grader error) is unusable, like a harness_error."""
    use: dict[tuple, dict] = {}
    for r in rows:
        if r["flow"] != flow or r["variant"] != variant:
            continue
        if r.get("outcome") == "harness_error" or r.get("adherence") is None:
            continue
        use[(r["task_id"], r["rep"])] = r
    return use


def fidelity_rate(rows: list[dict], flow: str, variant: str, prereg: dict, B: int = 10000,
                  family: str | None = None) -> dict:
    """Spec-adherence rate of one variant: mean over runs of the share of hard requirements
    met, with a cluster bootstrap interval over tasks. With `family`, the share of that grader
    family's criteria met (descriptive)."""
    use = _fid_usable(rows, flow, variant)
    pairs, full = [], []
    for (task, _rep), r in sorted(use.items()):
        if family is None:
            score = r["adherence"]
        else:
            met, total = (r.get("families") or {}).get(family, (0, 0))
            if not total:
                continue
            score = met / total
        pairs.append({"task_id": task, "score": score})
        full.append({"task_id": task, "score": 1.0 if score >= 1.0 else 0.0})
    tag = family or "all"
    boot = cluster_bootstrap(pairs, [], B, _rng(prereg, "PF", flow, variant, tag), levels=(0.95,))
    fb = cluster_bootstrap(full, [], B, _rng(prereg, "PF", flow, variant, tag, "full"), levels=(0.95,))
    return {"flow": flow, "variant": variant, "family": family, "runs": boot["pairs"],
            "tasks": boot["tasks"], "rate": boot["S"].get("est"), "ci95": boot["S"].get("ci95"),
            "full_rate": fb["S"].get("est"), "full_ci95": fb["S"].get("ci95")}


def fidelity_compare(rows: list[dict], flow: str, base: str, variant: str, prereg: dict,
                     B: int = 10000) -> dict:
    """Variant vs the person's current flow, paired by (task, rep). Adherence delta is
    variant - base (higher is better, margin fidelity.adherence_margin); cost is
    ln(variant / base) (lower is better, margin confirm.objective_margin). Decisions use the
    fidelity.decision_level interval; equivalence the 90% interval (06 conventions)."""
    f, c = prereg["fidelity"], prereg["confirm"]
    a, b = _fid_usable(rows, flow, base), _fid_usable(rows, flow, variant)
    keys = set(a) | set(b)
    drops = {"base": sum(1 for k in keys if k not in a), "variant": sum(1 for k in keys if k not in b)}
    pairs = []
    for k in sorted(set(a) & set(b)):
        ra, rb = a[k], b[k]
        ca, cb = ra.get("priced_cost_usd"), rb.get("priced_cost_usd")
        cost = math.log(cb / ca) if ca and cb and ca > 0 and cb > 0 else None
        pairs.append({"task_id": k[0], "score": rb["adherence"],
                      "adherence": rb["adherence"] - ra["adherence"], "cost": cost})
    lv = f["decision_level"]
    boot = cluster_bootstrap(pairs, ["adherence", "cost"], B, _rng(prereg, "PF", flow, base, variant),
                             levels=(0.95, 0.90, lv))
    T = boot["tasks"]
    labels = {}
    for m, better, margin in (("adherence", "higher", f["adherence_margin"]),
                              ("cost", "lower", c["objective_margin"])):
        md = boot[m]
        if md.get("est") is not None:
            md["ci_decision"] = md[_ci_key(lv)]
        labels[m] = metric_label(md, better, margin, T, c["min_tasks_per_set"])
    outcome = FID_OUTCOME[labels["adherence"]][labels["cost"]]
    notes = []
    gap = abs(drops["base"] - drops["variant"]) / len(keys) if keys else 0.0
    if gap > c["max_drop_gap"]:
        outcome = "INCONCLUSIVE"
        notes.append(f"drop-gap {gap:.3f} > {c['max_drop_gap']}")
    sd = stderr_metric_sd(pairs, "adherence")
    mdd = None
    if sd is not None and T:
        za = Z(1 - (1 - lv) / 2) + Z(0.8)
        mdd = za * sd / math.sqrt(T)
    return {"flow": flow, "base": base, "variant": variant, "pairs": boot["pairs"], "tasks": T,
            "adherence_delta": dict(boot["adherence"], label=labels["adherence"]),
            "cost_log_ratio": dict(boot["cost"], label=labels["cost"]),
            "decision_level": lv, "dropped": drops, "drop_gap": gap,
            "sd_task_delta": sd, "min_detectable_delta": mdd,
            "outcome": outcome, "notes": "; ".join(notes)}


def analyze_fidelity(plan: dict, rows: list[dict], prereg: dict, B: int = 10000) -> dict:
    """plan: {flow, base_variant, variants: {role: variant_id}, families: [..], gf1_pass}.
    Roles: contract, tier, ablate:<component>."""
    flow, base = plan["flow"], plan["base_variant"]
    roles = {"current": base, **plan["variants"]}
    rates = {role: fidelity_rate(rows, flow, v, prereg, B) for role, v in roles.items()}
    fams = {role: {fam: fidelity_rate(rows, flow, v, prereg, B, fam) for fam in plan.get("families", [])}
            for role, v in roles.items()}
    comps = {role: fidelity_compare(rows, flow, base, v, prereg, B)
             for role, v in plan["variants"].items()}
    valid = plan.get("gf1_pass") is True
    return {"flow": flow, "prereg_version": prereg.get("version"), "valid": valid,
            "rates": rates, "families": fams, "comparisons": comps,
            "notes": "" if valid else "GF1 grader validation not passed; results do not count"}


# --------------------------------------------------------------------------- CLI

def _read_jsonl(path: str) -> list[dict]:
    with open(path, encoding="utf-8") as fh:
        return [json.loads(l) for l in fh if l.strip()]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("sample-sizes")
    d = sub.add_parser("design")
    d.add_argument("--k", type=int, required=True)
    d.add_argument("--no-foldover", action="store_true")
    d.add_argument("--seed", help="prereg seed; required with --no-foldover")
    d.add_argument("--out")
    d.add_argument("--json")
    for name in ("item", "aa"):
        p = sub.add_parser(name)
        p.add_argument("--prereg", required=True)
        p.add_argument("--runs", required=True)
        p.add_argument("--judgments", required=True)
        p.add_argument("--plan", required=True)
        p.add_argument("--bootstrap", type=int, default=10000)
        if name == "item":
            p.add_argument("--interim", action="store_true")
            p.add_argument("--out", help="append the verdict line to this verdicts.jsonl")
    g = sub.add_parser("grader-validation")
    g.add_argument("--prereg", required=True)
    g.add_argument("--records", required=True)
    fp = sub.add_parser("fidelity")
    fp.add_argument("--prereg", required=True)
    fp.add_argument("--grades", required=True)
    fp.add_argument("--plan", required=True)
    fp.add_argument("--bootstrap", type=int, default=10000)
    fp.add_argument("--out", help="append the result line to this file")
    a = ap.parse_args(argv)

    if a.cmd == "grader-validation":
        res = grader_validation(_read_jsonl(a.records), load_prereg(a.prereg))
        print(json.dumps(res, indent=2))
        return 0 if res["pass"] else 1
    if a.cmd == "fidelity":
        with open(a.plan, encoding="utf-8") as fh:
            plan = json.load(fh)
        res = analyze_fidelity(plan, _read_jsonl(a.grades), load_prereg(a.prereg), a.bootstrap)
        line = json.dumps(res)
        if a.out:
            with open(a.out, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        print(line)
        return 0
    if a.cmd == "sample-sizes":
        print("help/hurt (decision level, alpha 0.05/3):",
              {S: n_help(S, alpha=0.05 / 3) for S in (0.9, 0.8, 0.75, 0.7, 0.65, 0.6)})
        print("equivalence:", {d_: n_equivalence(d_) for d_ in (0.2, 0.15, 0.1)})
        print("non-inferiority:", {d_: n_noninferiority(d_) for d_ in (0.2, 0.15, 0.1)})
        return 0
    if a.cmd == "design":
        des = build_design(a.k, not a.no_foldover, a.seed)
        ok, txt = check_design(des)
        if a.out:
            with open(a.out, "w", encoding="utf-8") as fh:
                fh.write(txt)
        if a.json:
            with open(a.json, "w", encoding="utf-8") as fh:
                json.dump(des, fh)
        sys.stdout.write(txt)
        return 0 if ok else 1
    prereg = load_prereg(a.prereg)
    runs, judgments = _read_jsonl(a.runs), _read_jsonl(a.judgments)
    with open(a.plan, encoding="utf-8") as fh:
        plan = json.load(fh)
    if a.cmd == "aa":
        tasks = plan.get("trigger_tasks") or plan.get("tasks")
        b = build_pairs(runs, judgments, plan["with_variant"], plan["without_variant"], tasks)
        boot = cluster_bootstrap(b["pairs"], ["cost", "checks_passed"], a.bootstrap,
                                 _rng(prereg, "T5"))
        groups: dict[str, list[float]] = {}
        for p in b["pairs"]:
            groups.setdefault(p["task_id"], []).append(p["score"])
        out = {"S": boot["S"], "pairs": boot["pairs"], "tasks": boot["tasks"],
               "tie_rate": sum(p["score"] == 0.5 for p in b["pairs"]) / max(1, len(b["pairs"])),
               # ~0 by construction in A/A; reported for information, never used for planning
               "icc_pair_score_aa": icc_oneway(list(groups.values())),
               "sd_task_mean_delta": {m: stderr_metric_sd(b["pairs"], m) for m in METRICS}}
        print(json.dumps(out, indent=2))
        return 0
    if a.interim:
        print(json.dumps(interim_look(plan, runs, judgments, prereg, a.bootstrap)))
        return 0
    rec = analyze_item(plan, runs, judgments, prereg, a.bootstrap)
    line = json.dumps(rec)
    if a.out:
        with open(a.out, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())

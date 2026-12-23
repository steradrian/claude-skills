"""Synthetic runs.jsonl / judgments.jsonl generator with known truth, for validating analyze.py.

Judge model (probit, per single-order call): perceived advantage of *with*
P = L + beta * (+1 if *with* is shown first else -1) + eps, eps ~ N(0, sigma_j);
|P| < tie_c -> tie, else the sign picks the winner. L = eta + u_task + e_pair is the pair's
latent advantage of *with*: u ~ N(0, sigma_u) is task-level effect heterogeneity (-> ICC),
e ~ N(0, sigma_e) pair-level spread. beta is position bias toward the first-shown side.
Both orders are judged independently given L; analyze.combine_orders makes 1 / 0.5 / 0.

True S (population mean of the combined pair score) is computed by numeric integration and
eta is solved for a target S.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field


from statistics import NormalDist

PHI = NormalDist().cdf


def sig(x: float) -> float:
    if x >= 0:
        return 1 / (1 + math.exp(-x))
    e = math.exp(x)
    return e / (1 + e)


def call_probs(L: float, with_first: bool, tie_c: float, sigma_j: float, beta: float):
    m = L + (beta if with_first else -beta)
    return PHI((m - tie_c) / sigma_j), PHI((-m - tie_c) / sigma_j)


def s_pair(L: float, tie_c: float, sigma_j: float, beta: float) -> float:
    w1, o1 = call_probs(L, True, tie_c, sigma_j, beta)
    w2, o2 = call_probs(L, False, tie_c, sigma_j, beta)
    return 0.5 + 0.5 * (w1 * w2 - o1 * o2)


def true_S(eta: float, sd: float, tie_c: float, sigma_j: float, beta: float) -> float:
    if sd == 0:
        return s_pair(eta, tie_c, sigma_j, beta)
    n, lo, hi = 801, -8.0, 8.0
    h = (hi - lo) / (n - 1)
    tot = 0.0
    for i in range(n):
        z = lo + i * h
        w = (1 if i in (0, n - 1) else (4 if i % 2 else 2))
        tot += w * s_pair(eta + sd * z, tie_c, sigma_j, beta) * math.exp(-z * z / 2)
    return tot * h / 3 / math.sqrt(2 * math.pi)


def solve_eta(target: float, sd: float, tie_c: float, sigma_j: float, beta: float) -> float:
    if abs(target - 0.5) < 1e-12:
        return 0.0
    lo, hi = -15.0, 15.0
    for _ in range(80):
        mid = (lo + hi) / 2
        if true_S(mid, sd, tie_c, sigma_j, beta) < target:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


@dataclass
class SetParams:
    n_tasks: int
    reps: int = 2
    S: float = 0.5                 # target true S
    sigma_u: float = 0.0           # task-level heterogeneity of the latent effect
    sigma_e: float = 1.0           # pair-level latent noise
    tie_c: float = 0.25            # tie zone half-width on the perceived-advantage scale
    sigma_j: float = 0.15          # judge per-call noise
    beta: float = 0.0              # position bias toward the first-shown side
    cost_effect: float = 0.0       # true mean ln(with/without) of priced cost
    cost_sd_task: float = 0.05     # task-level heterogeneity of the cost effect
    cost_sd_pair: float = 0.30     # pair-level noise of ln ratio
    chk_base: float = 1.5          # logit of check pass probability (mean over tasks)
    chk_sd_task: float = 1.0
    chk_shift: float = 0.0         # logit shift of pass probability for *with*
    p_err: float = 0.03            # first-attempt harness_error prob (re-run succeeds)
    drop_with: float = 0.0         # prob the with arm fails twice (pair dropped)
    drop_without: float = 0.0
    eta: float | None = field(default=None)

    def resolved_eta(self) -> float:
        if self.eta is None:
            sd = math.sqrt(self.sigma_u ** 2 + self.sigma_e ** 2)
            self.eta = solve_eta(self.S, sd, self.tie_c, self.sigma_j, self.beta)
        return self.eta


def gen_set(p: SetParams, rng: random.Random, prefix: str, with_v="V1", without_v="V0"):
    eta = p.resolved_eta()
    runs, judgments = [], []
    rid = 0

    def run_row(task, variant, pair, rep, order, outcome, cost, chk):
        nonlocal rid
        rid += 1
        return {"run_id": f"{prefix}-r{rid}", "task_id": task, "variant_id": variant, "rep": rep,
                "pair_id": pair, "arm_order": order, "outcome": outcome,
                "truncated": outcome in ("timeout", "budget_cap"),
                "priced_cost_usd": cost, "checks_passed": chk,
                "duration_ms": int(cost * 1e5), "usage": {"output": int(cost * 1e4)},
                "tool_calls": 10, "tool_errors": 0, "simulator_replies": 1}

    for t in range(p.n_tasks):
        task = f"{prefix}-t{t}"
        u = rng.gauss(0, p.sigma_u) if p.sigma_u else 0.0
        cu = rng.gauss(0, p.cost_sd_task) if p.cost_sd_task else 0.0
        chk_task = rng.gauss(p.chk_base, p.chk_sd_task)
        base_cost = math.exp(rng.gauss(math.log(0.8), 0.5))
        for rep in range(1, p.reps + 1):
            pair = f"{task}-p{rep}"
            with_first = rng.random() < 0.5
            lr = p.cost_effect + cu + rng.gauss(0, p.cost_sd_pair)
            cost_w = base_cost * math.exp(lr / 2)
            cost_o = base_cost * math.exp(-lr / 2)
            chk_w = rng.random() < sig(chk_task + p.chk_shift)
            chk_o = rng.random() < sig(chk_task)
            arm_rows = {}
            for arm, variant, cost, chk, pdrop in (
                    ("with", with_v, cost_w, chk_w, p.drop_with),
                    ("without", without_v, cost_o, chk_o, p.drop_without)):
                order = 1 if (arm == "with") == with_first else 2
                if rng.random() < pdrop:
                    runs.append(run_row(task, variant, pair, rep, order, "harness_error", 0.0, False))
                    runs.append(run_row(task, variant, pair, rep, order, "harness_error", 0.0, False))
                    arm_rows[arm] = None
                    continue
                if rng.random() < p.p_err:
                    runs.append(run_row(task, variant, pair, rep, order, "harness_error", 0.0, False))
                r = run_row(task, variant, pair, rep, order, "ok", cost, chk)
                runs.append(r)
                arm_rows[arm] = r
            if arm_rows["with"] is None or arm_rows["without"] is None:
                continue
            L = eta + u + rng.gauss(0, p.sigma_e)
            rw, ro = arm_rows["with"]["run_id"], arm_rows["without"]["run_id"]
            first = (rw, ro) if with_first else (ro, rw)
            for order in (first, (first[1], first[0])):
                L_first = L if order[0] == rw else -L
                P = L_first + p.beta + rng.gauss(0, p.sigma_j)
                w = "tie" if abs(P) < p.tie_c else ("A" if P > 0 else "B")
                judgments.append({"kind": "pairwise", "task_id": task, "runs": [rw, ro],
                                  "order": list(order), "winner": w, "error": None})
    return runs, judgments

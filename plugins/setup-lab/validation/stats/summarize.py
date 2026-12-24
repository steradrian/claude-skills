#!/usr/bin/env python3
"""results.json -> results.md (tables used by stats-report.md)."""
import json
import math
import os
import sys
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import sim  # noqa: E402
import gen as G  # noqa: E402

IN = sys.argv[1] if len(sys.argv) > 1 else "results.json"
OUT = sys.argv[2] if len(sys.argv) > 2 else "results.md"
R = json.load(open(os.path.join(HERE, IN)))
VERDICTS = ["KEEP", "ABSORBED", "HARMFUL", "TRADEOFF", "INCONCLUSIVE"]


def pct(x, n):
    return f"{100 * x / n:.1f}"


def ci(x, n):
    p = x / n
    h = 1.96 * math.sqrt(p * (1 - p) / n) if n else 0
    return f"{100 * p:.1f}% (±{100 * h:.1f})"


lines = ["# Simulation results", ""]
lines += ["## Verdict scenarios", "",
          "| Scenario | true S (trigger) | reps | expected | headline observed (±95% MC) | KEEP | ABS | HARM | TRADE | INCON | trigger Q+/Q=/Q-/Q? | mean S |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|"]
for name, spec in sim.VERDICT_SCENARIOS.items():
    rows = R.get(name)
    if not rows:
        continue
    n = len(rows)
    c = Counter(r["verdict"] for r in rows)
    q = Counter(r["tq"] for r in rows)
    tp = sim._trig_params(spec)
    tS = sim.true_S_of(tp)
    head = "; ".join(f"{k} {ci(c[k], n)}" for k in spec["key"])
    lines.append(f"| {name} | {tS:.3f} | {n} | {spec['expect']} | {head} | "
                 + " | ".join(pct(c[v], n) for v in VERDICTS)
                 + f" | {q['Q+']}/{q['Q=']}/{q['Q-']}/{q['Q?']} | {sum(r['S'] for r in rows) / n:.3f} |")
lines += ["", "### Component labels (share of replicates)", "",
          "| Scenario | trig cost eq | trig checks eq | trig obj equivalent | trig obj better | bys Q- | bys cost worse | bys checks worse | bys Q+ | bys cost better | bys checks better | bys not worse |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|"]
for name in sim.VERDICT_SCENARIOS:
    rows = R.get(name)
    if not rows:
        continue
    n = len(rows)
    f = lambda pred: pct(sum(1 for r in rows if pred(r)), n)
    lines.append("| " + " | ".join([
        name, f(lambda r: r["tcost"] == "equivalent"), f(lambda r: r["tchk"] == "equivalent"),
        f(lambda r: r["tobj"] == "equivalent"), f(lambda r: r["tobj"] == "better"),
        f(lambda r: r.get("bq") == "Q-"), f(lambda r: r.get("bcost") == "worse"),
        f(lambda r: r.get("bchk") == "worse"), f(lambda r: r.get("bq") == "Q+"),
        f(lambda r: r.get("bcost") == "better"), f(lambda r: r.get("bchk") == "better"),
        f(lambda r: r["bdir"] == "not worse")]) + " |")

lines += ["", "## Interim look (Haybittle-Peto, 99.9% at 50% of planned tasks)", "",
          "| Scenario | reps | stopped early | stop label Q+/Q- | trigger Q+ or Q- without interim | with interim |",
          "|---|---|---|---|---|---|"]
for name in sim.INTERIM_SCENARIOS:
    rows = R.get(name)
    if not rows:
        continue
    n = len(rows)
    st = sum(r["stop"] for r in rows)
    lab = Counter(r["interim_label"] for r in rows if r["stop"])
    a = sum(r["q_final_nointerim"] in ("Q+", "Q-") for r in rows)
    b = sum(r["q_with_interim"] in ("Q+", "Q-") for r in rows)
    lines.append(f"| {name} | {n} | {ci(st, n)} | {lab['Q+']}/{lab['Q-']} | {ci(a, n)} | {ci(b, n)} |")

lines += ["", "## Cluster-bootstrap coverage (true S = 0.65, true cost effect 0.10)", "",
          "| Tasks | ICC | reps | S 95% | S 90% | cost 95% | cost 90% |", "|---|---|---|---|---|---|---|"]
for name, (T, icc) in sim.COVERAGE.items():
    rows = R.get(name)
    if not rows:
        continue
    n = len(rows)
    lines.append(f"| {T} | {icc / 100:.1f} | {n} | " + " | ".join(
        ci(sum(r[k] for r in rows), n) for k in ("S95", "S90", "C95", "C90")) + " |")

lines += ["", "## Factorial screen (48 tasks, 1 rep; factors 1,2 redundant pair c=1.5; 4,5,6 planted +1.0/-0.8/+0.4; rest null)", ""]
for name in sim.FACTORIAL:
    rows = R.get(name)
    if not rows:
        continue
    n = len(rows)
    truth = rows[0]["truth"]
    k = len(truth)
    lines += [f"### {name} ({n} reps)", "",
              "| Factor | true effect | mean estimate | CI excludes 0 | BH flag |", "|---|---|---|---|---|"]
    for j in range(min(k, 7)):
        est = sum(r["factors"][j]["est"] for r in rows) / n
        ex = sum(r["factors"][j]["excl0"] for r in rows)
        fl = sum(r["factors"][j]["flag"] for r in rows)
        lines.append(f"| {j + 1} | {truth[j]:+.2f} | {est:+.3f} | {pct(ex, n)}% | {pct(fl, n)}% |")
    nulls = [j for j in range(k) if truth[j] == 0 and j != 2]
    ff = sum(r["factors"][j]["flag"] for r in rows for j in nulls)
    fdr_num = fdr_den = 0
    for r in rows:
        flags = [j for j in range(k) if r["factors"][j]["flag"]]
        if flags:
            fdr_den += 1
            fdr_num += sum(1 for j in flags if truth[j] == 0) / len(flags)
    lines.append(f"\nNull factors 7..{k} (excl. 3): BH flag rate {pct(ff, n * len(nulls))}%; "
                 f"empirical FDR (incl. factor 3) {fdr_num / max(1, fdr_den):.3f}\n")

open(os.path.join(HERE, OUT), "w").write("\n".join(lines) + "\n")
print("\n".join(lines))

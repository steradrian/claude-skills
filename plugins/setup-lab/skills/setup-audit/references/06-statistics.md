# Statistics: sample sizes, intervals, designs, verdict rules

Everything here is computed by `analyze.py` with the standard library. Every number
in a report carries its n and interval.

## Conventions

- An **arm** is a variant. For item *i*, **with** = baseline (item on), **without** =
  baseline minus *i*. Every delta is **with − without**.
- A **pair** = one task, one repetition, one run in each arm, same scaffold commit,
  same simulator context. Which arm runs first is random per pair (prereg `seed`) and
  recorded as `arm_order`.
- **Quality score of a pair** (from the two-order pairwise judgment, `05-judge.md`):
  1 if *with* wins, 0 if *without* wins, 0.5 for a tie. The item's quality estimate
  *S* is the mean over pairs (pair-weighted). *S* = 0.5 means no difference. Objective
  metrics, by contrast, are the mean of per-task means; the two differ when drops leave
  tasks with unequal numbers of pairs.
- **Clustering.** Pairs from the same task are correlated. All intervals use a
  **cluster bootstrap over tasks** (resample tasks with replacement, keep all of a
  task's pairs together; 10,000 resamples; prereg `seed`; percentile interval, taking
  order statistics ⌊B·α/2⌋ and ⌈B·(1 − α/2)⌉ − 1 of the B sorted resamples, counted
  from 0). Use
  at most `confirm.max_reps_per_task` repetitions per task per item; get n from more
  tasks, not more reps. A percentile bootstrap over few clusters is anti-conservative,
  so a set with fewer than `confirm.min_tasks_per_set` (10) tasks is labelled `Q?`,
  with every objective metric `unclear`. Even at 10–14 tasks the 95% percentile
  interval covers only about 90% (validation/stats), so report the task count next to
  every label.
- Every item is analysed on two task sets separately: its **trigger** tasks (where it
  should matter) and **bystander** tasks (where it should not). Never pool them for a
  verdict; they answer different questions.

## Failed runs

Outcomes are `ok`, `timeout`, `budget_cap` and `harness_error` (`04-harness.md`).

- `timeout` and `budget_cap` runs are judged as they are, with `truncated: true`
  shown to the judge for that side.
- `harness_error`: re-run once. If it fails again, drop the pair and count the drop
  against the arm that failed. After a re-run, the arm's run in the pair is its last
  run that is not a `harness_error`.
- If the two arms' dropped-pair rates differ by more than `confirm.max_drop_gap`
  (0.05), the verdict is `INCONCLUSIVE` whatever the numbers say, because unequal
  failures bias both *S* and cost. The rate is computed per item, pooled over the
  trigger and bystander sets: |drops *with* − drops *without*| ÷ planned pairs. At
  equal 5% drop rates per arm the rule fires 4–5% of the time (validation/stats).
- A pair whose `priced_cost_usd` is missing or ≤ 0 on either side is left out of the
  cost metric only.

## Sample sizes

All three tables assume binomial outcomes, no ties and independent pairs, with power
0.8 (z = 0.842). Each table is sized at the interval that decides it: the help/hurt
table at `confirm.decision_level` (0.98333), equivalence at the 90% interval and
non-inferiority at the 95% interval. Ties lower the variance; clustering raises it. Multiply each n by the design
effect `1 + (m − 1)·ICC`, where m is pairs per task
(`confirm.max_reps_per_task`) and ICC is `confirm.planning_icc` (0.3, set in the
prereg). Do not use T5's ICC: in an A/A test the arms are exchangeable, so its ICC
of pair scores is about 0 by construction, while clustering under a real effect comes
from item × task heterogeneity that A/A cannot see. At the interim look (§Early
stopping), recompute the ICC from the item's own trigger pairs and, if it is larger,
top the trigger set up to the larger n (within `confirm.max_pairs_per_set`).

*S* here is on the combined two-order scale (`05-judge.md` §Both orders). Frequent
ties or position disagreements shrink the *S* that a given judge preference produces
(in validation, a strong position bias turned 0.70 into 0.668), so read
`confirm.target_S` on that scale. The no-ties assumption is conservative for power:
at 67% ties, power at *S* = 0.6 was 56% against 34% without ties.

**To show an item helps (or hurts)** — decided on the `confirm.decision_level`
interval, two-sided α = 0.05/3, so z = 2.394 (one-sided α = 0.05/6):
n = ⌈((2.394·0.5 + 0.842·√(S(1−S))) / (S − 0.5))²⌉, i.e. variance 0.25 under the null
and S(1−S) at the true *S*.

| True *S* | Pairs needed |
|---|---|
| 0.90 | 14 |
| 0.80 | 27 |
| 0.75 | 40 |
| 0.70 | 63 |
| 0.65 | 114 |
| 0.60 | 259 |

**To show an item makes no difference (equivalence)** — two one-sided tests at
α = 0.05 each (the 90% interval within 0.5 ± δ; z = 1.645, and z = 1.282 for the
power of both tests), true *S* = 0.5. Equivalence does not use the decision level:
n = ⌈(1.645 + 1.282)² · 0.25 / δ²⌉.

| Margin δ | Pairs needed |
|---|---|
| 0.20 | 54 |
| 0.15 | 96 |
| 0.10 | 215 |

**To show a change is not worse (non-inferiority)** — 95% lower bound ≥ 0.5 − δ
(one-sided α = 0.025, z = 1.960; not the decision level), true *S* = 0.5: n = ⌈(1.960 + 0.842)² · 0.25 / δ²⌉.

| Margin δ | Pairs needed |
|---|---|
| 0.20 | 50 |
| 0.15 | 88 |
| 0.10 | 197 |

Read the asymmetry: big effects are cheap to find; **proving an item does nothing is
the expensive direction**. A run that stops at 6 pairs and calls everything
in-the-noise "absorbed" will delete helpful items. That is why `ABSORBED` has its own
equivalence test, and why cut-and-watch is limited to items with no fence and no sign
of helping.

## Planned n per item (P9)

| Candidate | Trigger set | Bystander set |
|---|---|---|
| help/hurt (BH-flagged, a firing skill or agent, or a fence of confidence ≥ medium) | help table at `confirm.target_S` (0.70 → 63 pairs × 1.3 = 82 pairs, 41 tasks) | `confirm.confirm_bystander_tasks` (48) × `confirm.max_reps_per_task` (2) = 96 pairs |
| `ABSORBED` candidate | equivalence table at `confirm.delta_trigger` (0.15 → 96 pairs × 1.3, capped at 100 pairs, 50 tasks) | same |
| `applies_to_all` item (P4) | the bystander sample itself, equivalence at `confirm.delta_bystander` (0.15 → 96 pairs × 1.3, capped at 100 pairs, 50 tasks) | none; its bystander column is `not worse` |

Each trigger n is multiplied by the design effect and capped at
`confirm.max_pairs_per_set` (100) per task set. The cap means effects below
*S* ≈ 0.65 are usually reported `INCONCLUSIVE` (34% power at *S* = 0.6 in
validation). P8 is used only for direction, never for n: its effects are differences
in absolute score (0–10), not *S*.

Top up every candidate's trigger set to ⌈planned n / `confirm.max_reps_per_task`⌉
tasks, using the P4 synthetic-prompt rules and P5 replayability. If fewer can be
built, write the achieved n and the power at that n into `confirm-plan.json` before
running, and tell the person.

## Objective metrics

Per pair, from `runs.jsonl`, averaged per task, with cluster bootstrap decision, 95% and 90%
intervals:

| Metric | Role | Delta per pair | `better` means |
|---|---|---|---|
| Cost: `priced_cost_usd`, every token at base rates (cache discounts ignored, so arm order cannot bias it) | primary | ln(with / without) | interval entirely below 0 |
| Checks passed: every check that passed at the start commit still passes | primary | +1 if only *with* passes, −1 if only *without* passes, else 0 | interval entirely above 0 |
| Duration, output tokens | secondary | ln(with / without) | interval entirely below 0 |
| Tool calls, tool errors, simulator replies | secondary | with − without | interval entirely below 0 |

Margins:

- `confirm.objective_margin` (0.10) for cost, duration and output tokens. These are
  ln-ratio metrics, so the margin is ±0.10 on the log scale (about ±10%).
- `confirm.checks_margin` (0.20, absolute) for checks passed. This margin is sized so
  that an inert item reaches `equivalent` at the planned 96–100 pairs with about 80%
  probability when check pass rates are 70–95%. At 0.10 the equivalence test has
  about 25% power at that n, because the per-pair delta is −1, 0 or +1 with an SD of
  about 0.6, and `ABSORBED` was then reached for only 17% of inert items.
- `confirm.count_margins` for the counts (each 0.5 × the T5 SD of the per-task mean
  delta, set before freezing). A count metric without a margin is labelled `better`,
  `worse` or `unclear` only, never `equivalent`.

**Decision interval.** Within each task set, the three primary decisions (Q+/Q−, cost
better/worse, checks better/worse) each use the `confirm.decision_level` interval
(1 − 0.05/3 ≈ 98.33%) in place of a 95% interval; equivalence keeps the 90% interval.
Each set gives three chances per direction to declare an effect, and an item has two
sets, so at 95% each an inert item got `KEEP` and `HARMFUL` about 7% of the time each
(10–12% when effects vary across tasks). With the decision level and the other rules
in this file, validation found 2.2% and 2.5% (3.4% and 2.7% when effects vary across
tasks). The decision level needs more pairs for the same power, so
the help/hurt table (§Sample sizes) is sized at this level to make that up. The
simulator in `validation/stats/sim.py` reproduces these rates.

Label per metric, in that metric's direction:

| Label | Rule |
|---|---|
| `better` | decision interval entirely on the better side of 0 **and** point estimate beyond the margin on that side |
| `worse` | the same on the worse side |
| `equivalent` | 90% interval within ±margin |
| `unclear` | otherwise |

Secondary metrics are reported with their labels but never enter a verdict; with
seven metrics tested each, letting all of them count would hand inert items
frequent false `HARMFUL` and `TRADEOFF` verdicts.

**Objective summary** for a task set, from the two primary metrics: `better` if one
is better and none worse; `worse` if one is worse and none better; `mixed` if both;
`equivalent` if both are equivalent; else `unclear`.

## Quality labels for a task set

Rows are checked in order and the first match wins, so an interval such as
[0.52, 0.64] is `Q+`, not `Q=`.

| Label | Rule |
|---|---|
| `Q+` | decision interval of *S* entirely above 0.5 |
| `Q−` | decision interval entirely below 0.5 |
| `Q=` | 90% interval within 0.5 ± δ (δ for that task set) |
| `Q?` | otherwise, or fewer than `confirm.min_tasks_per_set` tasks |

## Result for the trigger set

| Quality | Objective | Trigger result |
|---|---|---|
| Q+ | better, equivalent, unclear | better |
| Q+ | worse, mixed | mixed |
| Q− | worse, equivalent, unclear | worse |
| Q− | better, mixed | mixed |
| Q= | better | better |
| Q= | worse | worse |
| Q= | equivalent | equivalent |
| Q= | mixed, unclear | inconclusive |
| Q? with ≥ `confirm.min_tasks_per_set` tasks and the 95% lower bound of *S* ≥ 0.5 − δ | better | better |
| Q? | any | inconclusive |

The `Q?` row with a quality floor keeps a clear objective improvement (for example
more checks passing) from being lost only because the quality interval is wide. In
validation, this row alone raised `KEEP` for a checks-only improvement from 56% to
68%, with inert false `KEEP` unchanged. With every rule in this file it is 70% at the
planned help/hurt n, because the decision interval makes "checks better" harder to
reach.

## Direction on the bystander set

| Bystander column | Rule |
|---|---|
| `better` | Q+ or a primary metric better, and no Q− and no primary metric worse |
| `worse` | Q− or a primary metric worse, and no Q+ and no primary metric better |
| `mixed` | something better and something worse |
| `not worse` | none of these: no Q+, no Q−, no primary metric better or worse |

## Verdict (P9)

Rows: trigger result. Columns: bystander direction.

| Trigger \ Bystander | better | not worse | worse | mixed |
|---|---|---|---|---|
| **better** | KEEP | KEEP | TRADEOFF | TRADEOFF |
| **equivalent** | KEEP | ABSORBED | HARMFUL | TRADEOFF |
| **inconclusive** | KEEP | INCONCLUSIVE | HARMFUL* | TRADEOFF |
| **worse** | TRADEOFF | HARMFUL | HARMFUL | HARMFUL |
| **mixed** | TRADEOFF | TRADEOFF | HARMFUL | TRADEOFF |

\* Record as `HARMFUL` with the note "costs elsewhere; no evidence it helps where it
applies", and show the trigger interval. P10 proposes a narrower rewrite before
deletion when the fence shows a real failure behind it.

So `ABSORBED` = trigger `Q=` with both primary metrics equivalent, and a bystander set
that is not worse (no `Q−`, no primary metric worse). For every `ABSORBED` verdict,
report the largest *S* its trigger 90% interval does not exclude, so the reader sees
how much help could still be hiding. The margin decides what counts as "no
difference": with δ = 0.15, an item whose true *S* is 0.6 was `ABSORBED` in 20% of
validation runs. A person who would keep an item for an *S* of 0.6 should read
`absorbed_max_S`, not the verdict alone.

**Leans helpful.** Because of that 20%, an `ABSORBED` item gets a second flag,
`leans_helpful`, when its trigger point estimate *S* is at least
`confirm.leans_helpful_S` (0.55) or its trigger 90% interval's upper bound is at least
`confirm.leans_helpful_upper` (0.60). The verdict stays `ABSORBED`; it is shown to
the person as "ABSORBED — leans helpful", next to *S* and its interval, and it is
never deleted as part of a batch approval: deleting it needs its own explicit
approval (`08-apply-verify.md` §10.1). With δ = 0.15 the equivalence test caps the
upper bound at 0.65, so the 0.60 bound catches items whose interval reaches well into
the helpful side even when the point estimate is below 0.55.

`applies_to_all` items (P4) have no separate bystander set: their trigger set is the
bystander sample, judged at `confirm.delta_bystander`, and their bystander column is
`not worse`.

Skills and agents with trigger recall below `trigger_screen.min_recall` in P7 get
`NOT_FIRING` and are not ablated until fixed.

**Validity.** A verdict is valid only if the pooled T5 test held; for every stratum
that contributes ≥ 20% of the item's pairs and had its own T5 test, that test held;
the judge calibration is current; and the drop-gap rule above did not trigger.

**Transcript-only sensitivity.** Compute every verdict twice, with and without
`transcript-only` tasks, and report any verdict that changes.

**Provenance.** Every task has a provenance: `real` (replayed from a transcript),
`handpicked` (chosen by the person, P5.2) or `synthetic` (P5.3). Report *S* and n per
provenance for each task set (`by_provenance` in `verdicts.jsonl`, descriptive only),
recompute every verdict without `synthetic` tasks, and report any verdict that
changes. A verdict that rests mostly on synthetic tasks says so in the report.

## Early stopping (P9 only)

One interim look at `confirm.interim_look` (50%) of the planned trigger tasks is
allowed: stop early only if the **99.9%** interval already gives `Q+` or `Q−` on the
trigger set (Haybittle–Peto, which kept the false `Q±` rate at 5.6% against 5.0%
without the look in validation). Never stop early for equivalence. An early stop ends
the trigger set only; the bystander set always runs in full, and the verdict uses the
interim trigger numbers.

At the same look, recompute the ICC of pair scores from the item's trigger pairs
(`analyze.py item --interim` reports `icc_trigger` and `planned_after_interim`). If it
is above `confirm.planning_icc`, top the trigger set up to the n it implies, within
`confirm.max_pairs_per_set`, and record the new n in `confirm-plan.json` before
running more pairs.

## Multiple comparisons

- **P8 screen:** flags are computed on bystander tasks only. The family is every
  factor × {quality score, cost, checks passed}; each gets a two-sided sign test on
  per-task effects (tasks with an effect of exactly 0 are dropped from that test), and
  Benjamini–Hochberg runs at `screen.bh_q` across the family. A
  flag means "worth confirming", nothing more. Trigger sets are too small for this
  (the smallest two-sided sign-test p is 0.0625 at 5 tasks), so trigger effects are
  reported but never flagged; `07-screens-confirmation.md` decides who goes to P9.
- P9 uses fresh runs (new repetitions and, where possible, new tasks), so selecting
  items in P8 does not inflate P9's results.
- PF (`11-subagent-fidelity.md`) compares two roles with the person's current flow,
  so it decides at the `fidelity.decision_level` interval (0.975, that is 1 − 0.05/2)
  with the same bootstrap and labels.
- P9 controls the per-item false `KEEP` and false `HARMFUL` rate with the decision
  interval (§Objective metrics), not across items. The report states how many items
  were tested, so readers can expect about 1 in 20 inert items to get a false `KEEP`
  or `HARMFUL` verdict by chance.

## Factorial screen design (P8)

Testing ~40 factors one at a time is unaffordable at the sizes above. A two-level
fractional factorial design toggles many factors per configuration, and every run
informs every factor's estimate.

**Design size:** prereg `screen.design: auto` — the smallest Sylvester design with
at least k columns, starting at `H4` (P8 itself runs only from
`feasibility.min_factors` factors, `07-screens-confirmation.md`): `H4` if k ≤ 3 factors, `H8` if k ≤ 7, `H16` if k ≤ 15, `H32`
if k ≤ 31; otherwise group further (prose groups by topic, skills and agents by
domain) until k ≤ 31. With foldover every main effect is clear of two-factor
interactions at any of these sizes, so a larger design buys nothing but runs: 4
factors need 16 configurations, not 32. One combined design holds prose groups,
skills and agents. `analyze.py design` and `feasibility.py` use the same rule.

**Construction (Sylvester Hadamard):** `H1 = [[1]]`, `H(2n) = [[H, H], [H, −H]]`.
Drop the first column (all +1). Assign factor j to column j. Each row is a
configuration: +1 = factor included, −1 = excluded. Each factor is included in exactly
half the rows.

**Foldover** is required (`screen.foldover: true`, not budget-dependent): append the
negated rows. Without it, main effects are confounded with two-factor interactions
(column i × column j = column (i XOR j) in Sylvester order), so factors 1 and 2 alias
factor 3, factors 1 and 4 alias factor 5, and so on. Assigning factors in order puts
topic-adjacent, likely redundant factors on exactly these triples, and a redundant
pair then produces a full-size false effect on a third factor: in validation an inert
factor 3 was flagged 100% of the time without foldover and 3.5–5.5% with it. If the
budget forces dropping foldover, the person approves that at G6 (recorded in
`state.json.approvals`); assign factors to columns in a random order
(`analyze.py design --no-foldover --seed <prereg seed>`) and list the alias triples
from `design-check.txt` next to every flag in `screen.md`. A random order only spreads
the confounding: in validation it cut the false flag on factor 3 to 4.5–10.5%, but
raised the flag rate on other null factors from 2–3% to 5–10%.

**Verify before use (blocking):** every column sums to 0, every pair of columns has
dot product 0, and every main effect fully aliased with a two-factor interaction is
listed (zero with foldover). `analyze.py design` writes all three to
`RUN/results/design-check.txt`. Do not run a design that fails.

**Runs on bystander tasks:** every configuration × every task in the non-held-out
bystander pool, 1 repetition, task by task — all configurations of one task before
the next — so that stopping at the allocation drops whole tasks and every remaining
task stays balanced. Example: `H32` with foldover on 48 tasks = 64 × 48 = 3,072 runs.

**Runs on trigger tasks:** factor j's trigger tasks run only under baseline and
baseline − j, 1 repetition each — a paired screen. For `applies_to_all` factors the
bystander effect is the trigger estimate.

**Analysis per factor j.** Bystander: per task t,
`effect_tj = mean(score | j on) − mean(score | j off)` over that task's
configurations; report the mean over tasks with a cluster bootstrap interval; same
for each objective metric. Trigger: the mean paired difference
score(baseline) − score(baseline − j) with its interval. Scores are the absolute
judge scores (`05-judge.md`).

**Hierarchy.** A flagged prose group with several members is confirmed as one item
first. If the group is `ABSORBED`, every member is. If it is `KEEP`, propose a shorter
rewrite of the group (merging redundant units) and test the rewrite for
non-inferiority against the original group, rather than testing members one by one —
members that duplicate each other each look useless alone. A group of skills or
agents is different: its members are separate files with separate triggers, so
confirm the members of a `KEEP` skill or agent group individually.

## Non-inferiority (P10 rewrites, P11 regression, loop L5)

New config vs old on the given task set: pass if the 95% lower bound of *S* (new over
old) ≥ 0.5 − `regression.delta_ni` (0.15) and no primary objective metric is `worse`.

P11 runs `task_bank.heldout_tasks` (48) × `regression.heldout_reps` (2) = 96 pairs,
above the 88 the table requires. If the bank could not supply 48 held-out tasks and
the person approved the fallback at G5, the check is a **gross-regression** check at
`regression.fallback_delta_ni` (0.20) on at least `regression.fallback_heldout_tasks`
(25) tasks, and the report says so.

## Models

Every run uses the person's main model and effort from P0.1, pinned with `--model`
and `--effort` (no `--effort` when it is `unpinned`, P0.1). Agent definitions run as subagents of that session and use their own
frontmatter model automatically, as in real sessions. Results do not transfer across
models; the report says which model each verdict holds for.

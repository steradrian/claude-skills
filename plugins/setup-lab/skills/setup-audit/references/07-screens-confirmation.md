# P7 Trigger screen, P8 Factorial screen, P9 Confirmation

Before each batch: run `budget.py check`, check free disk and `CACHE`, set the
concurrency from the load average (`SKILL.md` rule 6), and record the batch in `state.json`. After each batch: run
`integrity.py`, record spend, delete scaffolds, update `next_action`
(`04-harness.md` §After every batch).

## P7 Trigger screen

Question: does each skill and agent fire when it should, and stay quiet when it
shouldn't? A skill that never fires has the same effect as no skill, so ablating it
says nothing about its content.

### Scope

Every model-invocable skill and agent in the baseline. Skip skills with
`disable-model-invocation: true` and commands (they run only when the person types
them); for those, the P1 usage count is the only evidence and is shown at G10.
Project skills and agents (`sk:proj-…`, `ag:proj-…`) load only in their own repo, so
every prompt for one runs in a scaffold of that repo.

### Prompts

Per item:

- **should-trigger:** ≥ `trigger_screen.pos_prompts` (5), real prompts from fences
  and the task bank first, synthetic to fill.
- **should-not-trigger:** ≥ `trigger_screen.neg_prompts` (5) near-misses: requests in
  the same domain that belong to a different item or to no item. Draw heavily from
  **collision groups** — items with overlapping purposes in the person's inventory,
  for example their review skills vs the built-in `/code-review`; their security
  skills, commands and agents vs the built-in `/security-review`; several debugging
  skills and agents; same-named user and plugin items that survived hygiene.

A prompt may not use the item's slash form or quote its description. Natural wording
taken from a real prompt is allowed even if it overlaps the item's name, because the
person's own descriptions list such phrases ("create a ticket") as triggers;
excluding them would bias recall low.

Built-in skills are part of the environment (they exist in real sessions), so they
stay present in the trigger-screen variant.

### Run

Mode `trigger`: baseline variant; stop the run at the first `Skill` or `Agent` tool
call, after `trigger_screen.max_tool_calls` (10) tool calls, or after
`trigger_screen.max_minutes` (3) minutes, whichever is first. Skills often fire only
after a few `Read`/`Grep` calls, so a lower call limit would cut real firings off.
`trigger_screen.reps` (2) repetitions per prompt. Record every item that fired
before the stop.

### Measure

- recall = share of should-trigger runs in which the item fired;
- false-fire rate = share of should-not runs in which it fired;
- a confusion matrix per collision group (rows: intended item; columns: item that fired).

`RUN/results/trigger.md` has one row per item with n and both rates, plus the matrices.

### Act

- Recall < `trigger_screen.min_recall` (0.5) → `NOT_FIRING`. Draft at most two
  improved descriptions (`sonnet`): state when to use it and when not, in the
  person's own words for those tasks, with concrete trigger phrases. Evaluate each on
  a **fresh** set of should and should-not prompts, not the ones used to diagnose
  (otherwise the description is tuned to the test). Accept the best if recall ≥
  `trigger_screen.min_recall` and false-fire ≤ `trigger_screen.max_false_fire` (0.2);
  it becomes a `replace` entry, and P8 tests the item with its new description.
  Otherwise `NOT_FIRING` stands.
- False-fire > `trigger_screen.max_false_fire`, or two items confusing each other in
  more than 30% of their runs → recorded for P10 (sharpen boundaries or merge).

### G7 checklist

| Check | Evidence |
|---|---|
| Every in-scope item has recall and false-fire rate with n | `trigger.md` |
| Collision matrices written | `trigger.md` |
| Description rewrites evaluated on fresh prompts only | `RUN/candidates/*/eval.md` |
| Items entering P8, with any replacements, listed | `RUN/results/p8-factors.json` |

---

## P8 Factorial screen

Question: of all factors, which plausibly matter, in which direction, and where?

In `partial` mode (`state.json.mode`) P8 is skipped: the named items go straight to
P9, and G8 records "skipped: partial mode" as its one check. In `full` mode with fewer
than `feasibility.min_factors` (4) factors, P8 is skipped too: every factor goes
straight to P9, because a screen of one to three factors only adds runs, and G8
records "skipped: fewer than feasibility.min_factors factors" (`feasibility.py`
counts runs the same way). Otherwise the design is the smallest that holds the
factors (4 factors: `H8`, 16 configurations with foldover), not a fixed `H16`.

### Factors

- Prose groups from `groups.json` (`BEHAVIOR`, `PROCEDURE`, `META`, `VISIBLE`, and the
  `ENFORCED` guard prose).
- Skills and agents that fire (P7).
- All of them in one combined design, sized by `screen.design` (`06-statistics.md`
  §Factorial screen design). If there are more than 31 factors, group skills and
  agents by domain (e.g. "PR workflow skills", "design skills") and prose groups by
  topic until they fit.
- Not factors (always on): `FACT` units, enforcement mechanisms, built-ins, anything
  the person marked keep-without-testing.

### Tasks

- **Bystander:** every task in the non-held-out bystander pool, under every design
  configuration.
- **Trigger:** each factor's trigger tasks, under baseline and baseline minus that
  factor only (a paired screen, 1 repetition). Items on the no-identifiable-purpose
  list have no trigger tasks and are screened on bystander tasks only.

### Run and score

Design per `06-statistics.md`, with foldover (verify it first). Run task by task: all configurations
of one bystander task before the next, so that stopping at the spend plan's P8
allocation drops whole tasks and keeps the design balanced. Score every run with the
absolute judge and the objective metrics. If stopped early, analyse the completed
tasks and record the lost power.

### Analyse

`RUN/results/screen.md`, one row per factor: members, always-on tokens, fence
confidence, effect on score and on each objective metric (mean, interval) on
bystander tasks and on trigger tasks separately, BH flag (bystander only). If the
person approved running without foldover, list next to each flag the alias triples
from `design-check.txt` that involve that factor.

### Shortlist for P9

First matching rule wins:

| Rule | Goes to P9 as |
|---|---|
| BH-flagged on bystander tasks, either direction | help/hurt candidate |
| A firing skill or agent (P7), or a factor with a fence (any member) of confidence `high` or `medium` | help/hurt candidate, whatever P8 shows |
| Always-on tokens ≥ `screen.token_threshold` (300), and the item has trigger tasks or is `applies_to_all` | `ABSORBED` candidate |
| No fence (confidence `none`) and a P8 trigger point estimate ≤ 0 (no trigger tasks counts as ≤ 0) | not confirmed; cut-and-watch candidate at G10, only with the person's approval |
| Anything else | not confirmed; listed at G10 as "screened only" and kept |

A flagged group with several members goes to P9 as the group first (hierarchy in
`06-statistics.md`). Write `RUN/results/shortlist.json`. Confirm the prereg hash has
not changed since G6.

### G8 checklist

| Check | Evidence |
|---|---|
| Design verified (column sums, orthogonality, alias listing); foldover used, or dropping it approved by the person and aliases listed next to every flag | `design-check.txt`, `state.json.approvals`, `screen.md` |
| Runs complete, or stopped at allocation on a whole-task boundary with lost power recorded | `runs.jsonl`, `screen.md` |
| Screen table with trigger and bystander effects separated; BH on bystander tasks only | `screen.md` |
| Shortlist written by the rules above | `shortlist.json` |
| Prereg hash unchanged since G6 | `state.json.prereg_hash` |

---

## P9 Confirmation

Question, for each shortlisted item: with versus without, blind, enough pairs, on
trigger and bystander tasks — which verdict?

### Per item

1. **Variant:** baseline minus the item (or minus the group). For `NOT_FIRING` items
   that got a better description, the *with* arm uses the new description.
2. **Tasks:** the item's trigger set, topped up as `06-statistics.md` §Planned n says
   (new synthetic prompts follow the P4 rules), and a bystander sample of
   `confirm.confirm_bystander_tasks` (48) from the non-held-out pool. For
   `applies_to_all` items the two are the same sample.
3. **Planned n** from `06-statistics.md` §Planned n, times the design effect at
   `confirm.planning_icc`, capped at `confirm.max_pairs_per_set`. Record it in
   `RUN/results/confirm-plan.json` before running, with the achieved n and the power
   at that n if the top-up fell short, and the synthetic share of each task set.
4. **Runs:** fresh runs only (never reuse P8 runs). Both arms per pair, same scaffold
   commit and simulator context, run back to back in the random `arm_order`.
5. **Judge:** pairwise, both orders.
6. **Interim look** at `confirm.interim_look` of the planned trigger tasks (rules in
   `06-statistics.md` §Early stopping): stop early on a 99.9% `Q+` or `Q−`, and top the
   trigger set up if the item's own ICC is above `confirm.planning_icc`.
7. **Verdict** from the table in `06-statistics.md`, including the drop-gap rule.
   Append to `RUN/results/verdicts.jsonl` with every number: n per set, *S* and
   intervals, objective deltas and intervals, labels, drops per arm, *S* and n per
   provenance, the verdict without synthetic tasks, judge model ID, prereg version.

### After all items

Re-run T6 and T7 once, at their fixed size (`controls.tasks` × `controls.reps`, and
`controls.moderate_pairs` for the moderate control), with the same judge model. If
either no longer passes, something drifted during P9 (judge model change, harness
change). Mark every P9 verdict suspect and stop.

### G9 checklist

| Check | Evidence |
|---|---|
| Every shortlisted item has a verdict with full numbers, or is recorded as not run with the person's verbatim approval | `verdicts.jsonl`, `confirm-plan.json`, `state.json.approvals` |
| Planned n written before each item ran | timestamps in `confirm-plan.json` vs first run |
| End-of-phase controls pass | `RUN/harness/acceptance/T6-recheck.md`, `T7-recheck.md` |
| Spend recorded and within plan | `state.json.budget` |

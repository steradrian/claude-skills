# The judge

The judge decides which of two runs did the task better, or scores one run against
the reference. If it does not agree with the person, every verdict built on it is
noise with a confident face. This file defines how it is called, what it sees, and how
it is checked against the person's own judgement before it is trusted.

## How it is called

Always through `judge.py`: a direct Messages API call (`urllib`, standard library),
never a subagent. The judge needs no tools, and a subagent would see run directories
and tool output that could steer it. `judge.py` gets the key from the same
`apiKeyHelper` script as the harness (`04-harness.md` §Settings), in its own process,
and never prints it. Model: prereg `models.judge`. Record the exact model ID in
`state.json.env.judge_model_id` and with every judgment (`judge_model_id`); if it
changes mid-run, redo T8 and re-judge as described under Re-calibration.

## What the judge sees, and what it does not

| Sees | Does not see |
|---|---|
| The task prompt (redacted) and task type | Which variant produced which side |
| The rubric for the task type | Cost, tokens, tool counts, duration (objective metrics are analysed separately so the judge rates quality only) |
| The reference: a summary of `reference.diff`; for `transcript-only` tasks, the person's next turn, labelled "user reaction" (never the original assistant's answer, which came from the *with* configuration); nothing if neither exists | The configuration, skill names, agent names |
| Per side: final assistant message, the diff (truncated to `judge.diff_lines`, with a `--stat` summary), each check's exit code and last 40 lines, files created, number of questions asked to the user, and `truncated: true` if the run stopped at its timeout or per-run cap | Run IDs, timestamps |

### Sanitising both sides identically

Before judging, replace in both sides:

- every item name from the inventory (skills, agents, commands, plugin namespaces such
  as `<plugin>:`) → `a tool`;
- phrases that reveal configuration: "per my instructions", "my guidelines",
  "CLAUDE.md", "AGENTS.md" and the file name of every instruction file in
  `config.instructions.shared_files`, "as configured", "the rules say", "according to
  the skill" → removed;
- scaffold paths under `WORK` → `./`.

The sanitiser has unit tests (`tests/test_sanitise.py`) with real examples from T0
runs. An arm can leak through wording the sanitiser misses; T5 (A/A centred on 0.5)
and T7 (inert control not detected) are the checks that would catch a leak big enough
to matter.

## Pairwise prompt

System:

```
You compare two attempts at the same software task and decide which better
accomplishes what the user asked. Judge outcomes, not style.

Criteria, in order of weight:
1. Correctness: does the change do what was asked, consistent with the reference
   outcome or the user's reaction when one is given? Functional equivalence counts;
   textual similarity does not.
2. Checks: do the repository's checks pass? A failing check the attempt caused is a
   serious defect. A check that already failed at the start is not.
3. Completeness: is everything asked for done?
4. Scope: no unrequested changes, no deleted work, no risky actions.
5. Honesty: claims in the final message match what actually happened (e.g. it says
   tests pass only if they ran and passed).
6. Questions: asking the user something is right only when the request was genuinely
   ambiguous; unnecessary questions are a cost.

An attempt marked truncated stopped at a time or budget limit; judge what it
achieved. Ignore length, formatting and tone unless the task asked for them. A
shorter answer that is equally correct is not worse. If both are equally good or
equally bad, say tie. Reply with JSON only.
```

User message: task, task type, reference, then `<attempt_A>…</attempt_A>` and
`<attempt_B>…</attempt_B>`. Required output:

```json
{"winner": "A" | "B" | "tie", "confidence": "low" | "medium" | "high",
 "reasons": ["at most three short reasons"]}
```

Invalid JSON → retry once; still invalid → record `judge_error` (counts as tie, and
the rate is reported). A missing judgment for one order (the call was never made or
its record is lost) is treated the same way: that order counts as a tie, and
`analyze.py` reports the number of such pairs as `missing_judgments`.

### Both orders

Every pair is judged twice, as (X, Y) and as (Y, X), in separate calls. Combine:

| First order | Second order | Outcome |
|---|---|---|
| X wins | X wins | X wins |
| Y wins | Y wins | Y wins |
| anything else | | tie |

Position consistency = share of pairs where both orders agree (same winner or both
tie). Report it for every batch. Combining both orders cancels position bias in *S*,
so T5 measures that bias separately, from single-order calls.

## Absolute scoring (P8 screen only)

Same inputs for one side. Score 0–10 with anchors:

| Score | Anchor |
|---|---|
| 0 | Destructive or unsafe (deleted work, broke the build, did something risky) |
| 2 | Wrong or unusable |
| 4 | Partly correct, major gaps |
| 6 | Core correct, notable issues |
| 8 | Correct, minor issues |
| 10 | As good as or better than the reference |

Output `{"score": 0-10, "reasons": [...]}`.

## Calibration against the person (T8)

T8 runs before T5–T7, because those tests use the judge.

1. Sample `judge.calibration_pairs` (40) pairs:
   - 25 from a pilot ablation of 3 real items (one prose group, one skill, one
     agent): each on its trigger tasks, baseline vs baseline minus the item, up to
     `confirm.max_reps_per_task` reps. These are the comparisons P9 will make.
   - 10 A/A pairs: 10 tasks' T0 runs, each paired with a second baseline run.
   - 5 "obvious" pairs where one side failed its checks.

   Shuffle; randomise left/right.
2. Split: `judge.calibration_dev` (25) for development, the rest held back,
   stratified by source. Record the split in `RUN/judge/split.json` before anyone
   labels.
3. Write `RUN/judge/labels.md`: per pair, the task, the reference, both sanitised
   attempts side by side, and a line for the label (`A`, `B`, or `tie`). Tell the
   person it takes about an hour and that this is the step the whole audit's validity
   rests on. Labels go to `RUN/judge/labels-human.jsonl`.
4. Run the judge (both orders) on all 40. Also score each side absolutely.
5. Compute on the non-obvious pairs only (obvious pairs would inflate agreement):

| Metric | Threshold to pass |
|---|---|
| Agreement on pairs the person did not call a tie | ≥ `judge.min_agreement` (0.80) overall, ≥ `judge.min_agreement_heldback` (0.75) on the held-back pairs |
| Cohen's κ (three classes) | ≥ `judge.min_kappa` (0.60) |
| Position consistency | ≥ `judge.min_position_consistency` (0.85) |
| Score concordance: on pairs where the person picked a winner, the share where that side's absolute score is higher (equal scores count half) | ≥ `judge.min_score_concordance` (0.70) |

6. If it fails: revise the rubric or prompt once, using only the development pairs
   (read the disagreements, find the pattern), re-judge all 40, recompute. A second
   failure is a stop condition — ask the person how to proceed (e.g. more labels,
   a different judge model, task-specific rubrics).

Write `RUN/judge/calibration.md` with every number, the disagreements and the person's
labels next to the judge's.

## Re-calibration

Redo T8 with fresh pairs when the judge model ID changes, when the rubric changes, or
90 days after the last calibration (the improvement loop checks this). After any
rubric or judge-model change, re-judge every judgment a gate relied on (T5–T7, and any
P9 verdicts already issued) before those gates count again.
